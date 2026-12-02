from __future__ import annotations

from typing import Any
from rapidfuzz import fuzz

from app.schemas.common import EvidenceItem, ExtractionMethod, MissingReason, VerificationStatus
from app.schemas.financial import ExtractedInvoiceLLM
from app.schemas.universal import PageContent
from app.universal.language import normalize_digits_only, normalize_unicode_text

TRACKED_INVOICE_FIELDS = [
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
    "total",
]


def _find_bbox_in_pages(quote: str, pages: list[PageContent], preferred_ref: str | None = None) -> tuple[str, dict[str, Any] | None]:
    target_norm = normalize_unicode_text(quote, normalize_digits=True).lower()
    ordered_pages = sorted(
        pages,
        key=lambda p: (0 if preferred_ref and p.page_or_sheet_ref == preferred_ref else 1, p.page_index),
    )
    for page in ordered_pages:
        if target_norm and target_norm in normalize_unicode_text(page.raw_text, normalize_digits=True).lower():
            for blk in page.layout_blocks:
                blk_norm = normalize_unicode_text(str(blk.get("text", "")), normalize_digits=True).lower()
                if target_norm in blk_norm or (len(blk_norm) > 3 and blk_norm in target_norm):
                    return page.page_or_sheet_ref, blk.get("bbox")
            return page.page_or_sheet_ref, None
    default_ref = preferred_ref or (pages[0].page_or_sheet_ref if pages else "page_1")
    return default_ref, None


def verify_quote_grounding(
    extracted_val: Any,
    quote: str | None,
    pages: list[PageContent],
    preferred_ref: str | None = None,
) -> tuple[VerificationStatus, str | None, str, dict[str, Any] | None]:
    """Deterministic source grounding check against raw/normalized page text."""
    full_raw = "\n".join(p.raw_text for p in pages)
    full_norm = normalize_unicode_text(full_raw, normalize_digits=True).lower()

    val_str = str(extracted_val).strip()
    candidate = (quote or val_str).strip()
    cand_norm = normalize_unicode_text(candidate, normalize_digits=True).lower()
    val_norm = normalize_digits_only(val_str).lower()

    if candidate and candidate in full_raw:
        ref, bbox = _find_bbox_in_pages(candidate, pages, preferred_ref)
        return VerificationStatus.GROUNDED_EXACT, candidate, ref, bbox

    if cand_norm and cand_norm in full_norm:
        ref, bbox = _find_bbox_in_pages(candidate, pages, preferred_ref)
        return VerificationStatus.GROUNDED_EXACT, candidate, ref, bbox

    if val_norm and val_norm in full_norm:
        ref, bbox = _find_bbox_in_pages(val_str, pages, preferred_ref)
        return VerificationStatus.GROUNDED_FUZZY, val_str, ref, bbox

    # Line-level fuzzy check for slightly OCR-corrupted strings
    best_line = None
    best_score = 0
    best_ref = preferred_ref or (pages[0].page_or_sheet_ref if pages else "page_1")
    for p in pages:
        for ln in p.raw_text.splitlines():
            ln_clean = ln.strip()
            if not ln_clean:
                continue
            score = fuzz.partial_ratio(cand_norm, normalize_unicode_text(ln_clean, normalize_digits=True).lower())
            if score > best_score:
                best_score = score
                best_line = ln_clean
                best_ref = p.page_or_sheet_ref

    if best_score >= 90 and best_line:
        _, bbox = _find_bbox_in_pages(best_line, pages, best_ref)
        return VerificationStatus.GROUNDED_FUZZY, best_line, best_ref, bbox

    return VerificationStatus.UNGROUNDED, None, best_ref, None


def build_invoice_evidence(
    extracted: ExtractedInvoiceLLM,
    normalized_values: dict[str, Any],
    pages: list[PageContent],
    extraction_method: ExtractionMethod,
    model_or_parser_version: str,
) -> list[EvidenceItem]:
    """Create write-once EvidenceItems with explicit MISSING status and deterministic grounding."""
    evidence_list: list[EvidenceItem] = []
    default_ref = pages[0].page_or_sheet_ref if pages else "page_1"

    for field in TRACKED_INVOICE_FIELDS:
        raw_val = getattr(extracted, field, None)
        norm_val = normalized_values.get(field)
        preferred_ref = extracted.field_page_refs.get(field, default_ref)

        if raw_val is None or str(raw_val).strip() == "":
            reason = extracted.missing_reasons.get(field, MissingReason.NOT_PRESENT_IN_SOURCE)
            evidence_list.append(
                EvidenceItem(
                    field_path=field,
                    original_text=None,
                    normalized_value=None,
                    missing_reason=reason,
                    page_or_sheet_ref=preferred_ref,
                    extraction_method=extraction_method,
                    model_or_parser_version=model_or_parser_version,
                    verification_status=VerificationStatus.MISSING,
                )
            )
            continue

        quote = extracted.evidence_quotes.get(field)
        v_status, matched_orig, ref, bbox = verify_quote_grounding(raw_val, quote, pages, preferred_ref)
        evidence_list.append(
            EvidenceItem(
                field_path=field,
                original_text=matched_orig,
                normalized_value=str(norm_val) if norm_val is not None else str(raw_val),
                missing_reason=None,
                page_or_sheet_ref=ref,
                bbox_json=bbox,
                extraction_method=extraction_method,
                model_or_parser_version=model_or_parser_version,
                verification_status=v_status,
            )
        )

    for idx, li in enumerate(extracted.line_items):
        field_path = f"line_items[{idx}]"
        if li.original_text:
            v_status, matched_orig, ref, bbox = verify_quote_grounding(
                li.original_text, li.original_text, pages, default_ref
            )
        else:
            v_status, matched_orig, ref, bbox = verify_quote_grounding(
                li.description or li.line_total or "", None, pages, default_ref
            )
        evidence_list.append(
            EvidenceItem(
                field_path=field_path,
                original_text=matched_orig,
                normalized_value=f"{li.description or ''} | total={li.line_total}",
                page_or_sheet_ref=ref,
                bbox_json=bbox,
                extraction_method=extraction_method,
                model_or_parser_version=model_or_parser_version,
                verification_status=v_status,
            )
        )

    return evidence_list


def compute_provisional_confidence_heuristic(
    pages: list[PageContent],
    evidence: list[EvidenceItem],
    has_critical_validation_error: bool,
) -> float:
    """Provisional deterministic heuristic v1 (NOT a calibrated statistical probability)."""
    ocr_confs = [p.ocr_confidence for p in pages if p.ocr_confidence is not None]
    mean_ocr = sum(ocr_confs) / len(ocr_confs) if ocr_confs else 0.7

    core_fields = {"invoice_number", "invoice_date", "supplier_name", "total", "currency"}
    core_items = [e for e in evidence if e.field_path in core_fields]
    present_ratio = (
        sum(1 for e in core_items if e.verification_status != VerificationStatus.MISSING) / len(core_items)
        if core_items
        else 0.0
    )

    non_missing = [e for e in evidence if e.verification_status != VerificationStatus.MISSING]
    grounded_ratio = (
        sum(
            1
            for e in non_missing
            if e.verification_status in {VerificationStatus.GROUNDED_EXACT, VerificationStatus.GROUNDED_FUZZY}
        )
        / len(non_missing)
        if non_missing
        else 0.0
    )

    math_score = 0.0 if has_critical_validation_error else 1.0
    score = 0.25 * mean_ocr + 0.30 * present_ratio + 0.25 * grounded_ratio + 0.20 * math_score
    return round(max(0.0, min(1.0, score)), 4)
