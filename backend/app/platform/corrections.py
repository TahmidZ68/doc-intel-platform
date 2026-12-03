from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import (
    ExtractionEvidence,
    FinancialLineItem,
    FinancialRecord,
    ManualCorrection,
    ValidationIssue,
    utcnow,
)
from app.financial.mapper import (
    normalize_currency,
    normalize_entity_name,
    normalize_invoice_number,
    parse_decimal,
    parse_invoice_date,
)
from app.financial.validator import validate_financial_record
from app.platform.audit import append_audit_log
from app.schemas.common import ComponentPresence, LineTaxMode, TaxMode, VerificationStatus
from app.schemas.financial import FinancialCorrectionRequest, NormalizedFinancialRecord, NormalizedLineItem

EDITABLE_HEADER_FIELDS = {
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "currency",
    "displayed_subtotal",
    "net_subtotal",
    "invoice_discount_amount",
    "shipping_amount",
    "additional_fees",
    "credit_or_adjustment",
    "tax_amount",
    "tax_mode",
    "line_tax_mode",
    "total",
    "is_credit_note",
}

MONETARY_HEADER_FIELDS = {
    "displayed_subtotal",
    "net_subtotal",
    "invoice_discount_amount",
    "shipping_amount",
    "additional_fees",
    "credit_or_adjustment",
    "tax_amount",
    "total",
}


def record_to_normalized(rec: FinancialRecord) -> NormalizedFinancialRecord:
    states = {
        k: ComponentPresence(v) if isinstance(v, str) else v
        for k, v in (rec.component_states_json or {}).items()
    }
    return NormalizedFinancialRecord(
        record_subtype=rec.record_subtype,
        source_location=rec.source_location,
        invoice_number=rec.invoice_number,
        normalized_invoice_number=rec.normalized_invoice_number,
        invoice_date=rec.invoice_date,
        supplier_name=rec.supplier_name,
        normalized_supplier=rec.normalized_supplier,
        customer_name=rec.customer_name,
        currency=rec.currency,
        displayed_subtotal=rec.displayed_subtotal,
        net_subtotal=rec.net_subtotal,
        invoice_discount_amount=rec.invoice_discount_amount,
        shipping_amount=rec.shipping_amount,
        additional_fees=rec.additional_fees,
        credit_or_adjustment=rec.credit_or_adjustment,
        tax_amount=rec.tax_amount,
        tax_mode=TaxMode(rec.tax_mode),
        line_tax_mode=LineTaxMode(rec.line_tax_mode),
        total=rec.total,
        is_credit_note=rec.is_credit_note,
        component_states=states,
        line_items=[
            NormalizedLineItem(
                line_index=li.line_index,
                description=li.description,
                quantity=li.quantity,
                unit_price=li.unit_price,
                line_discount_amount=li.line_discount_amount,
                tax_amount=li.tax_amount,
                line_total=li.line_total,
            )
            for li in rec.line_items
        ],
    )


def derive_field_verification_states(
    evidence_rows: list[ExtractionEvidence],
    corrections: list[ManualCorrection],
    review_status: str,
) -> list[dict[str, Any]]:
    """Derive current verification status without mutating write-once extraction_evidence."""
    latest_corr: dict[str, ManualCorrection] = {}
    for c in sorted(corrections, key=lambda x: x.created_at):
        latest_corr[c.field_path] = c

    derived: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for ev in evidence_rows:
        seen_paths.add(ev.field_path)
        corr = latest_corr.get(ev.field_path)
        effective_status = ev.verification_status
        effective_val = ev.normalized_value
        if corr is not None:
            effective_status = VerificationStatus.HUMAN_CORRECTED.value
            effective_val = corr.corrected_value
        elif review_status == "APPROVED" and ev.verification_status != VerificationStatus.MISSING.value:
            effective_status = VerificationStatus.HUMAN_VERIFIED.value

        derived.append(
            {
                "id": ev.id,
                "field_path": ev.field_path,
                "original_text": ev.original_text,
                "original_normalized_value": ev.normalized_value,
                "effective_value": effective_val,
                "missing_reason": ev.missing_reason,
                "page_or_sheet_ref": ev.page_or_sheet_ref,
                "row_index": ev.row_index,
                "bbox_json": ev.bbox_json,
                "extraction_method": ev.extraction_method,
                "model_or_parser_version": ev.model_or_parser_version,
                "original_verification_status": ev.verification_status,
                "effective_verification_status": effective_status,
                "corrected_by": corr.corrected_by if corr else None,
                "corrected_at": corr.created_at.isoformat() if corr else None,
            }
        )

    for fp, corr in latest_corr.items():
        if fp not in seen_paths:
            derived.append(
                {
                    "id": None,
                    "field_path": fp,
                    "original_text": None,
                    "original_normalized_value": corr.previous_value,
                    "effective_value": corr.corrected_value,
                    "missing_reason": None,
                    "page_or_sheet_ref": "manual_addition",
                    "row_index": None,
                    "bbox_json": None,
                    "extraction_method": "HUMAN_INPUT",
                    "model_or_parser_version": "manual_review",
                    "original_verification_status": VerificationStatus.MISSING.value,
                    "effective_verification_status": VerificationStatus.HUMAN_CORRECTED.value,
                    "corrected_by": corr.corrected_by,
                    "corrected_at": corr.created_at.isoformat(),
                }
            )
    return derived


def apply_financial_corrections(
    db: Session,
    rec: FinancialRecord,
    req: FinancialCorrectionRequest,
) -> FinancialRecord:
    """Apply header and line-item corrections to projection while keeping evidence & audit immutable."""
    before_snapshot = {
        "invoice_number": rec.invoice_number,
        "invoice_date": rec.invoice_date.isoformat() if rec.invoice_date else None,
        "supplier_name": rec.supplier_name,
        "customer_name": rec.customer_name,
        "currency": rec.currency,
        "displayed_subtotal": str(rec.displayed_subtotal) if rec.displayed_subtotal is not None else None,
        "tax_amount": str(rec.tax_amount) if rec.tax_amount is not None else None,
        "total": str(rec.total) if rec.total is not None else None,
        "line_count": len(rec.line_items),
    }

    ev_rows = db.execute(
        select(ExtractionEvidence).where(ExtractionEvidence.extraction_result_id == rec.extraction_result_id)
    ).scalars().all()
    ev_by_path = {e.field_path: e for e in ev_rows}
    states = dict(rec.component_states_json or {})

    # Header-level projection updates (never mutating write-once extraction_evidence)
    for field, new_val in req.header_updates.items():
        if field not in EDITABLE_HEADER_FIELDS:
            continue
        prev_val = getattr(rec, field)
        if field in MONETARY_HEADER_FIELDS:
            parsed = parse_decimal(new_val)
            setattr(rec, field, parsed)
            if parsed is None:
                states[field] = ComponentPresence.NOT_PRESENT.value
            elif parsed == Decimal("0"):
                states[field] = ComponentPresence.ZERO_CONFIRMED.value
            else:
                states[field] = ComponentPresence.VALUE_EXTRACTED.value
        elif field == "invoice_date":
            setattr(rec, field, parse_invoice_date(new_val))
        elif field == "currency":
            setattr(rec, field, normalize_currency(str(new_val) if new_val else None))
        elif field == "invoice_number":
            s_val = str(new_val).strip() if new_val else None
            rec.invoice_number = s_val
            rec.normalized_invoice_number = normalize_invoice_number(s_val)
        elif field == "supplier_name":
            s_val = str(new_val).strip() if new_val else None
            rec.supplier_name = s_val
            rec.normalized_supplier = normalize_entity_name(s_val)
        elif field == "is_credit_note":
            rec.is_credit_note = bool(new_val)
        else:
            setattr(rec, field, str(new_val).strip() if new_val is not None else None)

        ev = ev_by_path.get(field)
        db.add(
            ManualCorrection(
                financial_record_id=rec.id,
                target_table="financial_records",
                target_row_id=rec.id,
                field_path=field,
                evidence_id=ev.id if ev else None,
                previous_value=str(prev_val) if prev_val is not None else None,
                corrected_value=str(getattr(rec, field)) if getattr(rec, field) is not None else None,
                reason=req.reason,
                corrected_by=req.corrected_by,
            )
        )

    rec.component_states_json = states

    # Nested line-item updates, additions, and deletions
    items_by_id = {li.id: li for li in rec.line_items}
    for patch in req.line_item_patches:
        action = patch.action.upper()
        if action == "DELETE_LINE" and patch.line_item_id and patch.line_item_id in items_by_id:
            li = items_by_id[patch.line_item_id]
            db.add(
                ManualCorrection(
                    financial_record_id=rec.id,
                    target_table="financial_line_items",
                    target_row_id=li.id,
                    field_path=f"line_items[{li.line_index}]",
                    previous_value=f"{li.description} | total={li.line_total}",
                    corrected_value="DELETED",
                    reason=req.reason,
                    corrected_by=req.corrected_by,
                )
            )
            db.delete(li)
        elif action == "ADD_LINE":
            next_idx = max((x.line_index for x in rec.line_items), default=-1) + 1
            new_li = FinancialLineItem(
                financial_record_id=rec.id,
                line_index=patch.line_index if patch.line_index is not None else next_idx,
                description=patch.description,
                quantity=parse_decimal(patch.quantity),
                unit_price=parse_decimal(patch.unit_price),
                line_discount_amount=parse_decimal(patch.line_discount_amount),
                tax_amount=parse_decimal(patch.tax_amount),
                line_total=parse_decimal(patch.line_total),
            )
            db.add(new_li)
            db.flush()
            db.add(
                ManualCorrection(
                    financial_record_id=rec.id,
                    target_table="financial_line_items",
                    target_row_id=new_li.id,
                    field_path=f"line_items[{new_li.line_index}]",
                    previous_value=None,
                    corrected_value=f"{new_li.description} | total={new_li.line_total}",
                    reason=req.reason,
                    corrected_by=req.corrected_by,
                )
            )
        elif action == "UPDATE_LINE" and patch.line_item_id and patch.line_item_id in items_by_id:
            li = items_by_id[patch.line_item_id]
            for lf in ("description", "quantity", "unit_price", "line_discount_amount", "tax_amount", "line_total"):
                new_v = getattr(patch, lf)
                if new_v is None:
                    continue
                old_v = getattr(li, lf)
                parsed_v = str(new_v) if lf == "description" else parse_decimal(new_v)
                setattr(li, lf, parsed_v)
                db.add(
                    ManualCorrection(
                        financial_record_id=rec.id,
                        target_table="financial_line_items",
                        target_row_id=li.id,
                        field_path=f"line_items[{li.line_index}].{lf}",
                        previous_value=str(old_v) if old_v is not None else None,
                        corrected_value=str(parsed_v) if parsed_v is not None else None,
                        reason=req.reason,
                        corrected_by=req.corrected_by,
                    )
                )

    db.flush()
    db.refresh(rec)

    # Re-validate updated projection within the same modality group (PDF/image vs spreadsheet)
    from app.db.models import Document

    curr_doc = db.get(Document, rec.document_id)
    sheet_exts = {"xlsx", "xls", "csv"}
    is_sheet = curr_doc is not None and curr_doc.file_ext in sheet_exts
    modality_filter = Document.file_ext.in_(sheet_exts) if is_sheet else ~Document.file_ext.in_(sheet_exts)

    other_rows = db.execute(
        select(
            FinancialRecord.id,
            FinancialRecord.normalized_supplier,
            FinancialRecord.normalized_invoice_number,
            FinancialRecord.invoice_date,
            FinancialRecord.total,
        )
        .join(Document, FinancialRecord.document_id == Document.id)
        .where(FinancialRecord.version_id == Document.active_version_id, modality_filter)
    ).all()
    new_issues = validate_financial_record(record_to_normalized(rec), other_rows, current_record_id=rec.id)

    db.execute(delete(ValidationIssue).where(ValidationIssue.financial_record_id == rec.id))
    has_err = False
    for iss in new_issues:
        if iss.severity.value == "ERROR":
            has_err = True
        db.add(
            ValidationIssue(
                financial_record_id=rec.id,
                version_id=rec.version_id,
                rule_code=iss.rule_code,
                severity=iss.severity.value,
                field_name=iss.field_name,
                message=iss.message,
                details_json=iss.details_json,
                is_resolved=False,
            )
        )

    rec.needs_review = has_err
    rec.review_status = "CORRECTED"
    rec.updated_at = utcnow()

    after_snapshot = {
        "invoice_number": rec.invoice_number,
        "invoice_date": rec.invoice_date.isoformat() if rec.invoice_date else None,
        "supplier_name": rec.supplier_name,
        "customer_name": rec.customer_name,
        "currency": rec.currency,
        "displayed_subtotal": str(rec.displayed_subtotal) if rec.displayed_subtotal is not None else None,
        "tax_amount": str(rec.tax_amount) if rec.tax_amount is not None else None,
        "total": str(rec.total) if rec.total is not None else None,
        "line_count": len(rec.line_items),
        "needs_review": rec.needs_review,
    }
    append_audit_log(
        db,
        entity_type="financial_record",
        entity_id=rec.id,
        version_id=rec.version_id,
        action="MANUAL_CORRECTION",
        actor=req.corrected_by,
        before_json=before_snapshot,
        after_json=after_snapshot,
    )
    db.commit()
    db.refresh(rec)
    return rec
