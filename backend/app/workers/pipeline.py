from __future__ import annotations

import time
import traceback
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import (
    Document,
    DocumentChunk,
    DocumentClassification,
    DocumentPage,
    DocumentVersion,
    ExtractionEvidence,
    ExtractionResult,
    FinancialLineItem,
    FinancialRecord,
    ProcessingJob,
    ValidationIssue,
    utcnow,
)
from app.financial.anomaly import detect_review_indicators
from app.financial.mapper import map_llm_invoice_to_normalized, map_spreadsheet_to_financial_records
from app.financial.validator import validate_financial_record
from app.platform.audit import append_audit_log
from app.platform.search import chunk_text_segments, compute_embeddings
from app.schemas.common import (
    DocumentCategory,
    ExtractionMethod,
    IssueSeverity,
    MissingReason,
    VerificationStatus,
)
from app.schemas.financial import ExtractedInvoiceLLM
from app.schemas.universal import GenericDocumentExtraction, PageContent
from app.universal.classifier import classify_document_text
from app.universal.evidence import (
    build_invoice_evidence,
    compute_provisional_confidence_heuristic,
    verify_quote_grounding,
)
from app.universal.extractor import extract_generic_document, extract_invoice_structured
from app.universal.language import detect_script_and_language
from app.universal.pdf_extractor import extract_image_file_pages, get_pdf_page_count, stream_pdf_pages
from app.universal.segmentation import segment_pages
from app.universal.spreadsheet import parse_spreadsheet


FINANCIAL_CATEGORIES = {
    DocumentCategory.INVOICE,
    DocumentCategory.RECEIPT,
    DocumentCategory.PURCHASE_ORDER,
    DocumentCategory.STATEMENT,
}


def _persist_page(db: Session, doc_id: str, version_id: str, page: PageContent) -> None:
    existing = db.execute(
        select(DocumentPage).where(
            DocumentPage.version_id == version_id, DocumentPage.page_index == page.page_index
        )
    ).scalar_one_or_none()
    if existing is not None:
        return
    db.add(
        DocumentPage(
            document_id=doc_id,
            version_id=version_id,
            page_or_sheet_ref=page.page_or_sheet_ref,
            page_index=page.page_index,
            extraction_route=page.extraction_route,
            ocr_engine=page.ocr_engine,
            ocr_confidence=page.ocr_confidence,
            detected_script=page.detected_script.value,
            detected_language=page.detected_language,
            language_confidence=page.language_confidence,
            raw_text=page.raw_text,
            normalized_text=page.normalized_text,
            layout_blocks_json={"blocks": page.layout_blocks} if page.layout_blocks else None,
            status=page.status,
            error_message=page.error_message,
        )
    )


def _persist_financial_projection(
    db: Session,
    *,
    doc: Document,
    version_id: str,
    ext_result_id: str,
    extracted: ExtractedInvoiceLLM,
    pages_subset: list[PageContent],
    extraction_method: ExtractionMethod,
    model_or_parser_version: str,
    boundary_status: str,
    source_location: str,
) -> FinancialRecord:
    norm_rec = map_llm_invoice_to_normalized(extracted, source_location=source_location)
    norm_vals_map = {
        "invoice_number": norm_rec.invoice_number,
        "invoice_date": norm_rec.invoice_date.isoformat() if norm_rec.invoice_date else None,
        "supplier_name": norm_rec.supplier_name,
        "customer_name": norm_rec.customer_name,
        "currency": norm_rec.currency,
        "displayed_subtotal": str(norm_rec.displayed_subtotal) if norm_rec.displayed_subtotal is not None else None,
        "net_subtotal": str(norm_rec.net_subtotal) if norm_rec.net_subtotal is not None else None,
        "invoice_discount_amount": str(norm_rec.invoice_discount_amount) if norm_rec.invoice_discount_amount is not None else None,
        "shipping_amount": str(norm_rec.shipping_amount) if norm_rec.shipping_amount is not None else None,
        "additional_fees": str(norm_rec.additional_fees) if norm_rec.additional_fees is not None else None,
        "credit_or_adjustment": str(norm_rec.credit_or_adjustment) if norm_rec.credit_or_adjustment is not None else None,
        "tax_amount": str(norm_rec.tax_amount) if norm_rec.tax_amount is not None else None,
        "total": str(norm_rec.total) if norm_rec.total is not None else None,
    }
    ev_items = build_invoice_evidence(
        extracted=extracted,
        normalized_values=norm_vals_map,
        pages=pages_subset,
        extraction_method=extraction_method,
        model_or_parser_version=model_or_parser_version,
    )

    for ev in ev_items:
        db.add(
            ExtractionEvidence(
                extraction_result_id=ext_result_id,
                document_id=doc.id,
                version_id=version_id,
                field_path=ev.field_path,
                original_text=ev.original_text,
                normalized_value=ev.normalized_value,
                missing_reason=ev.missing_reason.value if ev.missing_reason else None,
                page_or_sheet_ref=ev.page_or_sheet_ref,
                row_index=ev.row_index,
                bbox_json=ev.bbox_json,
                extraction_method=ev.extraction_method.value,
                model_or_parser_version=ev.model_or_parser_version,
                verification_status=ev.verification_status.value,
            )
        )

    # Active same-modality records for duplicate detection (avoid false dupes between PDF and Excel reconciliation targets)
    sheet_exts = {"xlsx", "xls", "csv"}
    existing_rows = db.execute(
        select(
            FinancialRecord.id,
            FinancialRecord.normalized_supplier,
            FinancialRecord.normalized_invoice_number,
            FinancialRecord.invoice_date,
            FinancialRecord.total,
        )
        .join(Document, FinancialRecord.document_id == Document.id)
        .where(FinancialRecord.version_id == Document.active_version_id, ~Document.file_ext.in_(sheet_exts))
    ).all()

    issues = validate_financial_record(norm_rec, existing_rows)

    # Statistical review indicators (P2)
    if norm_rec.normalized_supplier:
        hist_totals = [
            row[0]
            for row in db.execute(
                select(FinancialRecord.total)
                .join(Document, FinancialRecord.document_id == Document.id)
                .where(
                    FinancialRecord.version_id == Document.active_version_id,
                    FinancialRecord.normalized_supplier == norm_rec.normalized_supplier,
                    FinancialRecord.total.isnot(None),
                )
            ).all()
        ]
        issues.extend(detect_review_indicators(norm_rec, hist_totals))

    if boundary_status == "AMBIGUOUS_SEGMENT_BOUNDARY":
        from app.schemas.financial import ValidationIssueOut

        issues.append(
            ValidationIssueOut(
                rule_code="AMBIGUOUS_SEGMENT_BOUNDARY",
                severity=IssueSeverity.WARNING,
                field_name="segment_ref",
                message="Multi-page segment boundary was uncertain; confirm invoice boundaries manually.",
            )
        )

    has_err = any(i.severity == IssueSeverity.ERROR for i in issues)
    has_ungrounded = any(e.verification_status == VerificationStatus.UNGROUNDED for e in ev_items)
    conf_h = compute_provisional_confidence_heuristic(pages_subset, ev_items, has_err)
    needs_review = has_err or has_ungrounded or boundary_status == "AMBIGUOUS_SEGMENT_BOUNDARY" or conf_h < 0.65

    fin_rec = FinancialRecord(
        document_id=doc.id,
        version_id=version_id,
        extraction_result_id=ext_result_id,
        source_location=norm_rec.source_location,
        record_subtype=norm_rec.record_subtype,
        invoice_number=norm_rec.invoice_number,
        normalized_invoice_number=norm_rec.normalized_invoice_number,
        invoice_date=norm_rec.invoice_date,
        supplier_name=norm_rec.supplier_name,
        normalized_supplier=norm_rec.normalized_supplier,
        customer_name=norm_rec.customer_name,
        currency=norm_rec.currency,
        displayed_subtotal=norm_rec.displayed_subtotal,
        net_subtotal=norm_rec.net_subtotal,
        invoice_discount_amount=norm_rec.invoice_discount_amount,
        shipping_amount=norm_rec.shipping_amount,
        additional_fees=norm_rec.additional_fees,
        credit_or_adjustment=norm_rec.credit_or_adjustment,
        tax_amount=norm_rec.tax_amount,
        tax_mode=norm_rec.tax_mode.value,
        line_tax_mode=norm_rec.line_tax_mode.value,
        total=norm_rec.total,
        is_credit_note=norm_rec.is_credit_note,
        component_states_json={k: v.value for k, v in norm_rec.component_states.items()},
        confidence_heuristic=conf_h,
        needs_review=needs_review,
        review_status="UNREVIEWED",
    )
    db.add(fin_rec)
    db.flush()

    for li in norm_rec.line_items:
        db.add(
            FinancialLineItem(
                financial_record_id=fin_rec.id,
                line_index=li.line_index,
                description=li.description,
                quantity=li.quantity,
                unit_price=li.unit_price,
                line_discount_amount=li.line_discount_amount,
                tax_amount=li.tax_amount,
                line_total=li.line_total,
            )
        )

    for iss in issues:
        db.add(
            ValidationIssue(
                financial_record_id=fin_rec.id,
                version_id=version_id,
                rule_code=iss.rule_code,
                severity=iss.severity.value,
                field_name=iss.field_name,
                message=iss.message,
                details_json=iss.details_json,
                is_resolved=False,
            )
        )

    return fin_rec


def process_document_version(
    db: Session,
    document_id: str,
    version_id: str,
    job_id: str,
    settings: Settings | None = None,
    can_retry: bool = False,
) -> None:
    cfg = settings or get_settings()
    t_start = time.perf_counter()

    doc = db.get(Document, document_id)
    job = db.get(ProcessingJob, job_id)
    if not doc or not job:
        return

    job.status = "RUNNING"
    job.attempt_count += 1
    job.started_at = utcnow()
    doc.status = "PROCESSING"
    db.commit()

    file_path = Path(doc.storage_path)
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cost = Decimal("0")

    try:
        all_pages: list[PageContent] = []
        failed_units = 0

        if doc.file_ext == "pdf":
            total_pages = get_pdf_page_count(file_path)
            doc.page_count = total_pages
            job.total_units = total_pages
            db.commit()

            chunk_size = max(1, cfg.page_chunk_size)
            for start_idx in range(0, total_pages, chunk_size):
                end_idx = min(total_pages, start_idx + chunk_size)
                chunk_pages = list(stream_pdf_pages(file_path, start_page=start_idx, end_page=end_idx))
                for p in chunk_pages:
                    _persist_page(db, doc.id, version_id, p)
                    all_pages.append(p)
                    if p.status == "FAILED":
                        failed_units += 1
                job.completed_units = len(all_pages) - failed_units
                job.failed_units = failed_units
                db.commit()

        elif doc.file_ext in {"jpg", "png", "tiff"}:
            frames = extract_image_file_pages(file_path)
            doc.page_count = len(frames)
            job.total_units = len(frames)
            for p in frames:
                _persist_page(db, doc.id, version_id, p)
                all_pages.append(p)
                if p.status == "FAILED":
                    failed_units += 1
            job.completed_units = len(all_pages) - failed_units
            job.failed_units = failed_units
            db.commit()

        elif doc.file_ext in {"xlsx", "xls", "csv"}:
            sheets = parse_spreadsheet(file_path, doc.file_ext)
            doc.page_count = len(sheets)
            job.total_units = len(sheets)
            for sh in sheets:
                _persist_page(db, doc.id, version_id, sh.page_content)
                all_pages.append(sh.page_content)
            job.completed_units = len(sheets)
            db.commit()

            # Spreadsheet financial record mapping (duplicate check scoped to spreadsheets)
            existing_rows = db.execute(
                select(
                    FinancialRecord.id,
                    FinancialRecord.normalized_supplier,
                    FinancialRecord.normalized_invoice_number,
                    FinancialRecord.invoice_date,
                    FinancialRecord.total,
                )
                .join(Document, FinancialRecord.document_id == Document.id)
                .where(
                    FinancialRecord.version_id == Document.active_version_id,
                    Document.file_ext.in_({"xlsx", "xls", "csv"}),
                )
            ).all()

            for sh in sheets:
                cls_out = classify_document_text(sh.page_content.normalized_text, file_ext=doc.file_ext)
                db.add(
                    DocumentClassification(
                        document_id=doc.id,
                        version_id=version_id,
                        segment_ref=sh.sheet_name,
                        category=cls_out.category.value,
                        confidence_heuristic=cls_out.confidence_heuristic,
                        classifier_source=cls_out.classifier_source,
                        rationale=cls_out.rationale,
                    )
                )
                mapped_list = map_spreadsheet_to_financial_records(sh)
                for norm_rec, ev_items in mapped_list:
                    ext_res = ExtractionResult(
                        document_id=doc.id,
                        version_id=version_id,
                        segment_ref=norm_rec.source_location,
                        boundary_confidence=1.0,
                        boundary_status="CLEAR",
                        schema_type="FinancialRecord",
                        raw_json=norm_rec.model_dump(mode="json"),
                        model_or_parser_version="pandas_openpyxl_xlrd_v1",
                        prompt_version="deterministic_sheet_v1",
                        confidence_heuristic=1.0,
                    )
                    db.add(ext_res)
                    db.flush()

                    for ev in ev_items:
                        db.add(
                            ExtractionEvidence(
                                extraction_result_id=ext_res.id,
                                document_id=doc.id,
                                version_id=version_id,
                                field_path=ev.field_path,
                                original_text=ev.original_text,
                                normalized_value=ev.normalized_value,
                                missing_reason=ev.missing_reason.value if ev.missing_reason else None,
                                page_or_sheet_ref=ev.page_or_sheet_ref,
                                row_index=ev.row_index,
                                bbox_json=ev.bbox_json,
                                extraction_method=ev.extraction_method.value,
                                model_or_parser_version=ev.model_or_parser_version,
                                verification_status=ev.verification_status.value,
                            )
                        )

                    issues = validate_financial_record(norm_rec, existing_rows)
                    has_err = any(i.severity == IssueSeverity.ERROR for i in issues)
                    conf_h = compute_provisional_confidence_heuristic([sh.page_content], ev_items, has_err)
                    fin_rec = FinancialRecord(
                        document_id=doc.id,
                        version_id=version_id,
                        extraction_result_id=ext_res.id,
                        source_location=norm_rec.source_location,
                        record_subtype=norm_rec.record_subtype,
                        invoice_number=norm_rec.invoice_number,
                        normalized_invoice_number=norm_rec.normalized_invoice_number,
                        invoice_date=norm_rec.invoice_date,
                        supplier_name=norm_rec.supplier_name,
                        normalized_supplier=norm_rec.normalized_supplier,
                        customer_name=norm_rec.customer_name,
                        currency=norm_rec.currency,
                        displayed_subtotal=norm_rec.displayed_subtotal,
                        net_subtotal=norm_rec.net_subtotal,
                        invoice_discount_amount=norm_rec.invoice_discount_amount,
                        shipping_amount=norm_rec.shipping_amount,
                        additional_fees=norm_rec.additional_fees,
                        credit_or_adjustment=norm_rec.credit_or_adjustment,
                        tax_amount=norm_rec.tax_amount,
                        tax_mode=norm_rec.tax_mode.value,
                        line_tax_mode=norm_rec.line_tax_mode.value,
                        total=norm_rec.total,
                        is_credit_note=norm_rec.is_credit_note,
                        component_states_json={k: v.value for k, v in norm_rec.component_states.items()},
                        confidence_heuristic=conf_h,
                        needs_review=has_err,
                        review_status="UNREVIEWED",
                    )
                    db.add(fin_rec)
                    db.flush()
                    for li in norm_rec.line_items:
                        db.add(
                            FinancialLineItem(
                                financial_record_id=fin_rec.id,
                                line_index=li.line_index,
                                description=li.description,
                                quantity=li.quantity,
                                unit_price=li.unit_price,
                                line_discount_amount=li.line_discount_amount,
                                tax_amount=li.tax_amount,
                                line_total=li.line_total,
                            )
                        )
                    for iss in issues:
                        db.add(
                            ValidationIssue(
                                financial_record_id=fin_rec.id,
                                version_id=version_id,
                                rule_code=iss.rule_code,
                                severity=iss.severity.value,
                                field_name=iss.field_name,
                                message=iss.message,
                                details_json=iss.details_json,
                                is_resolved=False,
                            )
                        )
                    existing_rows.append(
                        (fin_rec.id, fin_rec.normalized_supplier, fin_rec.normalized_invoice_number, fin_rec.invoice_date, fin_rec.total)
                    )

        # Document-level script & language summary
        combined_norm = "\n".join(p.normalized_text for p in all_pages if p.normalized_text)
        doc_lang = detect_script_and_language(combined_norm)
        doc.detected_script = doc_lang.detected_script.value
        doc.detected_language = doc_lang.detected_language
        doc.language_confidence = doc_lang.language_confidence

        # PDF / Image segmentation, classification & extraction
        if doc.file_ext in {"pdf", "jpg", "png", "tiff"}:
            segments = segment_pages(all_pages)
            top_category = DocumentCategory.UNKNOWN.value
            for seg in segments:
                seg_pages = [p for p in all_pages if p.page_index in seg.page_indices]
                cls_out = classify_document_text(seg.normalized_text, file_ext=doc.file_ext)
                if top_category == DocumentCategory.UNKNOWN.value:
                    top_category = cls_out.category.value
                db.add(
                    DocumentClassification(
                        document_id=doc.id,
                        version_id=version_id,
                        segment_ref=seg.segment_ref,
                        category=cls_out.category.value,
                        confidence_heuristic=cls_out.confidence_heuristic,
                        classifier_source=cls_out.classifier_source,
                        rationale=cls_out.rationale,
                    )
                )

                if cls_out.category in FINANCIAL_CATEGORIES:
                    llm_out = extract_invoice_structured(seg.raw_text, cls_out.category, settings=cfg)
                    total_prompt_tokens += llm_out.prompt_tokens
                    total_completion_tokens += llm_out.completion_tokens
                    total_cost += Decimal(str(llm_out.estimated_cost_usd))

                    ext_res = ExtractionResult(
                        document_id=doc.id,
                        version_id=version_id,
                        segment_ref=seg.segment_ref,
                        boundary_confidence=seg.boundary_confidence,
                        boundary_status=seg.boundary_status,
                        schema_type="FinancialRecord",
                        raw_json=llm_out.parsed.model_dump(mode="json"),
                        model_or_parser_version=llm_out.model_or_parser_version,
                        prompt_version=cfg.prompt_version,
                        confidence_heuristic=cls_out.confidence_heuristic,
                    )
                    db.add(ext_res)
                    db.flush()

                    # Determine primary extraction method for segment
                    has_ocr = any(p.extraction_route != "DIGITAL" for p in seg_pages)
                    if llm_out.used_llm:
                        ext_method = ExtractionMethod.LLM_STRUCTURED
                    elif has_ocr:
                        first_eng = next((p.ocr_engine or "" for p in seg_pages if p.ocr_engine), "")
                        ext_method = ExtractionMethod.OCR_TESSERACT if "tesseract" in first_eng else ExtractionMethod.OCR_RAPIDOCR
                    else:
                        ext_method = ExtractionMethod.DIGITAL_PDF

                    fin_rec = _persist_financial_projection(
                        db,
                        doc=doc,
                        version_id=version_id,
                        ext_result_id=ext_res.id,
                        extracted=llm_out.parsed,
                        pages_subset=seg_pages,
                        extraction_method=ext_method,
                        model_or_parser_version=llm_out.model_or_parser_version,
                        boundary_status=seg.boundary_status,
                        source_location=seg.segment_ref,
                    )
                    ext_res.confidence_heuristic = fin_rec.confidence_heuristic
                else:
                    llm_out = extract_generic_document(seg.raw_text, cls_out.category, settings=cfg)
                    total_prompt_tokens += llm_out.prompt_tokens
                    total_completion_tokens += llm_out.completion_tokens
                    total_cost += Decimal(str(llm_out.estimated_cost_usd))
                    gen: GenericDocumentExtraction = llm_out.parsed

                    ext_res = ExtractionResult(
                        document_id=doc.id,
                        version_id=version_id,
                        segment_ref=seg.segment_ref,
                        boundary_confidence=seg.boundary_confidence,
                        boundary_status=seg.boundary_status,
                        schema_type="GenericDocument",
                        raw_json=gen.model_dump(mode="json"),
                        model_or_parser_version=llm_out.model_or_parser_version,
                        prompt_version=cfg.prompt_version,
                        confidence_heuristic=cls_out.confidence_heuristic,
                    )
                    db.add(ext_res)
                    db.flush()

                    for field_name in ("title", "document_number", "document_date", "summary"):
                        val = getattr(gen, field_name, None)
                        if val is None:
                            db.add(
                                ExtractionEvidence(
                                    extraction_result_id=ext_res.id,
                                    document_id=doc.id,
                                    version_id=version_id,
                                    field_path=field_name,
                                    original_text=None,
                                    normalized_value=None,
                                    missing_reason=MissingReason.NOT_PRESENT_IN_SOURCE.value,
                                    page_or_sheet_ref=seg.page_refs[0] if seg.page_refs else seg.segment_ref,
                                    extraction_method=ExtractionMethod.LLM_STRUCTURED if llm_out.used_llm else ExtractionMethod.DIGITAL_PDF,
                                    model_or_parser_version=llm_out.model_or_parser_version,
                                    verification_status=VerificationStatus.MISSING.value,
                                )
                            )
                        else:
                            v_st, orig, ref, bbox = verify_quote_grounding(val, gen.evidence_quotes.get(field_name), seg_pages)
                            db.add(
                                ExtractionEvidence(
                                    extraction_result_id=ext_res.id,
                                    document_id=doc.id,
                                    version_id=version_id,
                                    field_path=field_name,
                                    original_text=orig,
                                    normalized_value=str(val),
                                    page_or_sheet_ref=ref,
                                    bbox_json=bbox,
                                    extraction_method=ExtractionMethod.LLM_STRUCTURED if llm_out.used_llm else ExtractionMethod.DIGITAL_PDF,
                                    model_or_parser_version=llm_out.model_or_parser_version,
                                    verification_status=v_st.value,
                                )
                            )
            doc.category = top_category
        else:
            doc.category = DocumentCategory.INVOICE.value

        # Build versioned search chunks + embeddings
        chunk_specs = chunk_text_segments(
            [(p.page_or_sheet_ref, p.detected_language, p.raw_text, p.normalized_text) for p in all_pages]
        )
        if chunk_specs:
            embs = compute_embeddings([c["normalized_content"] for c in chunk_specs], settings=cfg)
            for c_spec, emb in zip(chunk_specs, embs):
                db.add(
                    DocumentChunk(
                        document_id=doc.id,
                        version_id=version_id,
                        page_or_sheet_ref=c_spec["page_or_sheet_ref"],
                        chunk_index=c_spec["chunk_index"],
                        detected_language=c_spec["detected_language"],
                        raw_content=c_spec["raw_content"],
                        normalized_content=c_spec["normalized_content"],
                        embedding=emb,
                    )
                )

        # Synchronize authoritative active_version_id and document_versions.is_active atomically
        db.execute(
            update(DocumentVersion).where(DocumentVersion.document_id == doc.id).values(is_active=False)
        )
        db.execute(
            update(DocumentVersion).where(DocumentVersion.id == version_id).values(is_active=True)
        )
        doc.active_version_id = version_id

        final_status = "PARTIAL" if failed_units > 0 and job.completed_units > 0 else ("FAILED" if failed_units > 0 and job.completed_units == 0 else "COMPLETED")
        doc.status = final_status
        job.status = final_status
        job.tokens_prompt = total_prompt_tokens
        job.tokens_completion = total_completion_tokens
        job.estimated_cost_usd = total_cost
        job.completed_at = utcnow()
        job.duration_ms = int((time.perf_counter() - t_start) * 1000)

        append_audit_log(
            db,
            entity_type="document",
            entity_id=doc.id,
            version_id=version_id,
            action="PROCESSED",
            actor="worker",
            after_json={
                "status": final_status,
                "pages": doc.page_count,
                "category": doc.category,
                "language": doc.detected_language,
                "duration_ms": job.duration_ms,
            },
        )
        db.commit()

    except Exception as exc:
        db.rollback()
        doc = db.get(Document, document_id)
        job = db.get(ProcessingJob, job_id)
        if doc and job:
            err_code = getattr(exc, "code", "PROCESSING_ERROR")
            non_retryable = err_code in {
                "ENCRYPTED_PDF_UNSUPPORTED",
                "EMPTY_PDF",
                "CORRUPT_PDF",
                "PDF_PAGE_LIMIT_EXCEEDED",
                "SPREADSHEET_ROW_LIMIT_EXCEEDED",
            } or "CORRUPT" in str(exc).upper()
            will_retry = can_retry and not non_retryable
            doc.status = "PROCESSING" if will_retry else "FAILED"
            doc.error_code = None if will_retry else err_code
            doc.error_message = str(exc)[:500]
            job.status = "RETRYING" if will_retry else "FAILED"
            job.error_trace = traceback.format_exc()[-4000:]
            if not will_retry:
                job.completed_at = utcnow()
                job.duration_ms = int((time.perf_counter() - t_start) * 1000)
            append_audit_log(
                db,
                entity_type="processing_job",
                entity_id=job.id,
                version_id=version_id,
                action="RETRY_SCHEDULED" if will_retry else "FAILED",
                actor="worker",
                after_json={"error": str(exc)[:300]},
            )
            db.commit()
        raise
