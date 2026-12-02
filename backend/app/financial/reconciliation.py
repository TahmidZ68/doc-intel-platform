from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from rapidfuzz import fuzz

from app.financial.mapper import get_currency_quantum
from app.schemas.financial import NormalizedFinancialRecord


@dataclass
class ReconcileRecordInput:
    record_id: str
    document_id: str
    version_id: str
    filename: str
    record: NormalizedFinancialRecord


def _diff_decimal(field: str, a: Decimal | None, b: Decimal | None, tol: Decimal) -> dict[str, Any] | None:
    if a is None and b is None:
        return None
    if a is None or b is None:
        return {
            "field": field,
            "source_value": str(a) if a is not None else None,
            "target_value": str(b) if b is not None else None,
            "delta": None,
            "severity": "ERROR",
        }
    delta = a - b
    if abs(delta) > tol:
        return {
            "field": field,
            "source_value": str(a),
            "target_value": str(b),
            "delta": str(delta),
            "severity": "ERROR",
        }
    return None


def _compare_line_items(src: NormalizedFinancialRecord, tgt: NormalizedFinancialRecord, tol: Decimal) -> list[dict[str, Any]]:
    diffs: list[dict[str, Any]] = []
    # If either side is a summary-level record without line items (e.g., summary Excel ledger), skip line diffing
    if not src.line_items or not tgt.line_items:
        return diffs
    if len(src.line_items) != len(tgt.line_items):
        diffs.append(
            {
                "field": "line_items.count",
                "source_value": len(src.line_items),
                "target_value": len(tgt.line_items),
                "delta": len(src.line_items) - len(tgt.line_items),
                "severity": "ERROR",
            }
        )

    used_tgt: set[int] = set()
    for s_li in src.line_items:
        best_idx = None
        best_score = -1
        for j, t_li in enumerate(tgt.line_items):
            if j in used_tgt:
                continue
            if s_li.description and t_li.description:
                sc = fuzz.token_sort_ratio(s_li.description.lower(), t_li.description.lower())
            elif s_li.line_total is not None and t_li.line_total is not None and abs(s_li.line_total - t_li.line_total) <= tol:
                sc = 90
            else:
                sc = 0
            if sc > best_score:
                best_score = sc
                best_idx = j

        if best_idx is None or best_score < 70:
            diffs.append(
                {
                    "field": f"line_items[{s_li.line_index}]",
                    "source_value": f"{s_li.description} ({s_li.line_total})",
                    "target_value": None,
                    "delta": "MISSING_IN_TARGET",
                    "severity": "ERROR",
                }
            )
            continue

        used_tgt.add(best_idx)
        t_li = tgt.line_items[best_idx]
        for sub_field in ("quantity", "unit_price", "line_total"):
            d = _diff_decimal(f"line_items[{s_li.line_index}].{sub_field}", getattr(s_li, sub_field), getattr(t_li, sub_field), tol)
            if d:
                diffs.append(d)

    for j, t_li in enumerate(tgt.line_items):
        if j not in used_tgt:
            diffs.append(
                {
                    "field": f"target_line_items[{t_li.line_index}]",
                    "source_value": None,
                    "target_value": f"{t_li.description} ({t_li.line_total})",
                    "delta": "MISSING_IN_SOURCE",
                    "severity": "ERROR",
                }
            )
    return diffs


def compare_record_pair(src: ReconcileRecordInput, tgt: ReconcileRecordInput) -> list[dict[str, Any]]:
    """Compare ALL financial fields & line items; never equate records solely because total matches."""
    s = src.record
    t = tgt.record
    tol = max(get_currency_quantum(s.currency or t.currency) * 2, Decimal("0.02"))
    diffs: list[dict[str, Any]] = []

    if s.normalized_invoice_number != t.normalized_invoice_number:
        diffs.append(
            {
                "field": "invoice_number",
                "source_value": s.invoice_number,
                "target_value": t.invoice_number,
                "delta": "MISMATCH",
                "severity": "ERROR",
            }
        )

    if s.normalized_supplier and t.normalized_supplier:
        sup_sim = fuzz.token_sort_ratio(s.normalized_supplier, t.normalized_supplier)
        if sup_sim < 85:
            diffs.append(
                {
                    "field": "supplier_name",
                    "source_value": s.supplier_name,
                    "target_value": t.supplier_name,
                    "delta": f"similarity={sup_sim}",
                    "severity": "ERROR",
                }
            )
    elif s.supplier_name != t.supplier_name:
        diffs.append(
            {
                "field": "supplier_name",
                "source_value": s.supplier_name,
                "target_value": t.supplier_name,
                "delta": "MISSING_SIDE",
                "severity": "WARNING",
            }
        )

    if s.customer_name and t.customer_name:
        if fuzz.token_sort_ratio(s.customer_name.lower(), t.customer_name.lower()) < 85:
            diffs.append(
                {
                    "field": "customer_name",
                    "source_value": s.customer_name,
                    "target_value": t.customer_name,
                    "delta": "MISMATCH",
                    "severity": "WARNING",
                }
            )

    if s.invoice_date != t.invoice_date:
        diffs.append(
            {
                "field": "invoice_date",
                "source_value": s.invoice_date.isoformat() if s.invoice_date else None,
                "target_value": t.invoice_date.isoformat() if t.invoice_date else None,
                "delta": "DATE_MISMATCH",
                "severity": "ERROR",
            }
        )

    if s.currency != t.currency:
        diffs.append(
            {
                "field": "currency",
                "source_value": s.currency,
                "target_value": t.currency,
                "delta": "CURRENCY_MISMATCH",
                "severity": "ERROR",
            }
        )

    for num_field in (
        "displayed_subtotal",
        "invoice_discount_amount",
        "shipping_amount",
        "additional_fees",
        "credit_or_adjustment",
        "tax_amount",
        "total",
    ):
        d = _diff_decimal(num_field, getattr(s, num_field), getattr(t, num_field), tol)
        if d:
            diffs.append(d)

    diffs.extend(_compare_line_items(s, t, tol))
    return diffs


def reconcile_record_sets(
    sources: list[ReconcileRecordInput],
    targets: list[ReconcileRecordInput],
    algorithm_version: str = "recon_v1.0",
) -> dict[str, Any]:
    """Unified PDF-PDF and PDF-Excel reconciliation with exact-first then controlled fuzzy matching."""
    findings: list[dict[str, Any]] = []
    matched_targets: set[int] = set()

    # Check intra-set duplicates first
    seen_src: dict[str, int] = {}
    for idx, src in enumerate(sources):
        inv_key = src.record.normalized_invoice_number
        if inv_key and inv_key in seen_src:
            findings.append(
                {
                    "source_record_id": src.record_id,
                    "target_record_id": None,
                    "source_version_id": src.version_id,
                    "target_version_id": None,
                    "algorithm_version": algorithm_version,
                    "match_status": "DUPLICATE",
                    "match_method": "EXACT_INVOICE_NO",
                    "match_score": 100.0,
                    "matched_invoice_number": src.record.invoice_number,
                    "field_diffs_json": [],
                    "evidence_json": {
                        "source_ref": {"file": src.filename, "location": src.record.source_location},
                        "duplicate_of_record_id": sources[seen_src[inv_key]].record_id,
                    },
                    "explanation": f"Duplicate invoice number {src.record.invoice_number} within source set.",
                }
            )
        elif inv_key:
            seen_src[inv_key] = idx

    for src in sources:
        s = src.record
        best_j: int | None = None
        best_method = "UNMATCHED"
        best_score = 0.0

        # Pass 1: Exact normalized invoice number
        if s.normalized_invoice_number:
            for j, tgt in enumerate(targets):
                if j in matched_targets:
                    continue
                if tgt.record.normalized_invoice_number == s.normalized_invoice_number:
                    sup_sim = (
                        fuzz.token_sort_ratio(s.normalized_supplier, tgt.record.normalized_supplier)
                        if s.normalized_supplier and tgt.record.normalized_supplier
                        else 100.0
                    )
                    if sup_sim >= 60 or len(targets) == 1:
                        best_j = j
                        best_method = "EXACT_INVOICE_NO"
                        best_score = float(sup_sim)
                        break

        # Pass 2: Controlled fuzzy fallback (supplier + date proximity + close total)
        if best_j is None and s.normalized_supplier and s.total is not None:
            for j, tgt in enumerate(targets):
                if j in matched_targets:
                    continue
                t = tgt.record
                if not t.normalized_supplier or t.total is None:
                    continue
                sup_sim = fuzz.token_sort_ratio(s.normalized_supplier, t.normalized_supplier)
                date_ok = (
                    s.invoice_date is not None
                    and t.invoice_date is not None
                    and abs((s.invoice_date - t.invoice_date).days) <= 2
                )
                total_ok = abs(s.total - t.total) <= Decimal("0.05")
                if sup_sim >= 85 and date_ok and total_ok:
                    best_j = j
                    best_method = "FUZZY_COMPOSITE"
                    best_score = float(sup_sim)
                    break

        if best_j is None:
            findings.append(
                {
                    "source_record_id": src.record_id,
                    "target_record_id": None,
                    "source_version_id": src.version_id,
                    "target_version_id": None,
                    "algorithm_version": algorithm_version,
                    "match_status": "MISSING_IN_TARGET",
                    "match_method": "UNMATCHED",
                    "match_score": None,
                    "matched_invoice_number": s.invoice_number,
                    "field_diffs_json": [],
                    "evidence_json": {
                        "source_ref": {"file": src.filename, "location": s.source_location, "total": str(s.total)},
                    },
                    "explanation": f"Invoice {s.invoice_number or src.record_id} present in source but missing in target.",
                }
            )
            continue

        matched_targets.add(best_j)
        tgt = targets[best_j]
        diffs = compare_record_pair(src, tgt)
        status = "EXACT_MATCH" if not diffs else "DISCREPANCY"

        total_matched_note = ""
        if diffs and s.total is not None and tgt.record.total is not None and s.total == tgt.record.total:
            total_matched_note = " Note: totals match, but underlying fields or line items diverge."

        findings.append(
            {
                "source_record_id": src.record_id,
                "target_record_id": tgt.record_id,
                "source_version_id": src.version_id,
                "target_version_id": tgt.version_id,
                "algorithm_version": algorithm_version,
                "match_status": status,
                "match_method": best_method,
                "match_score": best_score,
                "matched_invoice_number": s.invoice_number or tgt.record.invoice_number,
                "field_diffs_json": diffs,
                "evidence_json": {
                    "source_ref": {"file": src.filename, "location": s.source_location, "version_id": src.version_id},
                    "target_ref": {"file": tgt.filename, "location": tgt.record.source_location, "version_id": tgt.version_id},
                },
                "explanation": (
                    "All compared fields and line items match."
                    if not diffs
                    else f"{len(diffs)} field/line discrepancies detected.{total_matched_note}"
                ),
            }
        )

    for j, tgt in enumerate(targets):
        if j not in matched_targets:
            t = tgt.record
            findings.append(
                {
                    "source_record_id": None,
                    "target_record_id": tgt.record_id,
                    "source_version_id": None,
                    "target_version_id": tgt.version_id,
                    "algorithm_version": algorithm_version,
                    "match_status": "MISSING_IN_SOURCE",
                    "match_method": "UNMATCHED",
                    "match_score": None,
                    "matched_invoice_number": t.invoice_number,
                    "field_diffs_json": [],
                    "evidence_json": {
                        "target_ref": {"file": tgt.filename, "location": t.source_location, "total": str(t.total)},
                    },
                    "explanation": f"Invoice {t.invoice_number or tgt.record_id} present in target but missing in source.",
                }
            )

    summary = {
        "source_count": len(sources),
        "target_count": len(targets),
        "exact_matches": sum(1 for f in findings if f["match_status"] == "EXACT_MATCH"),
        "discrepancies": sum(1 for f in findings if f["match_status"] == "DISCREPANCY"),
        "missing_in_target": sum(1 for f in findings if f["match_status"] == "MISSING_IN_TARGET"),
        "missing_in_source": sum(1 for f in findings if f["match_status"] == "MISSING_IN_SOURCE"),
        "duplicates": sum(1 for f in findings if f["match_status"] == "DUPLICATE"),
    }
    return {"summary": summary, "findings": findings}
