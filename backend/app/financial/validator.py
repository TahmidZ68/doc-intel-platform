from __future__ import annotations

from decimal import Decimal
from typing import Iterable

from app.financial.mapper import get_currency_quantum
from app.schemas.common import ComponentPresence, IssueSeverity, LineTaxMode, TaxMode
from app.schemas.financial import NormalizedFinancialRecord, ValidationIssueOut


def _neutral_if_absent(value: Decimal | None, state: ComponentPresence | None) -> tuple[Decimal | None, bool]:
    """Return (Decimal value, is_usable). UNCERTAIN blocks definitive arithmetic assertions."""
    if state == ComponentPresence.UNCERTAIN:
        return None, False
    if value is not None:
        return value, True
    if state in (None, ComponentPresence.NOT_PRESENT):
        return Decimal("0"), True
    return None, False


def validate_financial_record(
    record: NormalizedFinancialRecord,
    existing_records: Iterable[tuple[str, str | None, str | None, object | None, Decimal | None]] = (),
    current_record_id: str | None = None,
) -> list[ValidationIssueOut]:
    """Deterministic Decimal validation honoring missing-vs-zero, tax-inclusive, and mixed-tax safety."""
    issues: list[ValidationIssueOut] = []
    quantum = get_currency_quantum(record.currency)
    exact_tol = max(quantum * 2, Decimal("0.02") if quantum <= Decimal("0.01") else quantum * 2)
    pct_tol = max(exact_tol, abs(record.total or Decimal("0")) * Decimal("0.005"))

    # Mandatory fields check (receipts often lack invoice numbers)
    required = ["invoice_date", "supplier_name", "total", "currency"]
    if record.record_subtype != "RECEIPT":
        required.insert(0, "invoice_number")

    for req_field in required:
        if getattr(record, req_field) is None:
            issues.append(
                ValidationIssueOut(
                    rule_code="MISSING_REQUIRED_FIELD",
                    severity=IssueSeverity.ERROR,
                    field_name=req_field,
                    message=f"Required field '{req_field}' is missing or could not be extracted.",
                )
            )

    # Guard against negative totals when no credit note flag was extracted
    if record.total is not None and record.total < Decimal("0") and not record.is_credit_note:
        issues.append(
            ValidationIssueOut(
                rule_code="UNEXPECTED_NEGATIVE_VALUE",
                severity=IssueSeverity.ERROR,
                field_name="total",
                message=f"Negative total ({record.total}) detected without credit note indicator.",
            )
        )

    # Emit insufficiency warning rather than hard mismatch if components were uncertain
    uncertain_fields = [k for k, st in record.component_states.items() if st == ComponentPresence.UNCERTAIN]
    if uncertain_fields:
        issues.append(
            ValidationIssueOut(
                rule_code="INSUFFICIENT_FINANCIAL_COMPONENTS",
                severity=IssueSeverity.WARNING,
                field_name=",".join(uncertain_fields),
                message=f"Uncertain financial components prevent definitive total verification: {uncertain_fields}.",
                details_json={"uncertain_fields": uncertain_fields},
            )
        )

    # Line-item arithmetic consistency
    line_sum = Decimal("0")
    lines_complete = bool(record.line_items)
    for li in record.line_items:
        if li.line_total is None:
            lines_complete = False
            continue
        line_sum += li.line_total
        if li.quantity is not None and li.unit_price is not None:
            disc = li.line_discount_amount or Decimal("0")
            ltax = li.tax_amount or Decimal("0")
            expected_base = (li.quantity * li.unit_price) - disc
            if abs(expected_base - li.line_total) > exact_tol and abs((expected_base + ltax) - li.line_total) > exact_tol:
                issues.append(
                    ValidationIssueOut(
                        rule_code="LINE_ITEM_ARITHMETIC_MISMATCH",
                        severity=IssueSeverity.ERROR,
                        field_name=f"line_items[{li.line_index}]",
                        message=(
                            f"Line {li.line_index + 1} qty({li.quantity})*price({li.unit_price})"
                            f"-disc({disc}) does not match line_total({li.line_total})."
                        ),
                    )
                )

    # Document-level arithmetic (skipped when subtotal/total missing or components uncertain)
    disc, disc_ok = _neutral_if_absent(record.invoice_discount_amount, record.component_states.get("invoice_discount_amount"))
    ship, ship_ok = _neutral_if_absent(record.shipping_amount, record.component_states.get("shipping_amount"))
    fees, fees_ok = _neutral_if_absent(record.additional_fees, record.component_states.get("additional_fees"))
    cred, cred_ok = _neutral_if_absent(record.credit_or_adjustment, record.component_states.get("credit_or_adjustment"))
    tax, tax_ok = _neutral_if_absent(record.tax_amount, record.component_states.get("tax_amount"))

    if record.total is None or record.displayed_subtotal is None or not all([disc_ok, ship_ok, fees_ok, cred_ok, tax_ok]):
        if not uncertain_fields:
            issues.append(
                ValidationIssueOut(
                    rule_code="INSUFFICIENT_FINANCIAL_COMPONENTS",
                    severity=IssueSeverity.WARNING,
                    field_name="total",
                    message="Missing subtotal or total prevents full arithmetic verification.",
                )
            )
    else:
        sub = record.displayed_subtotal
        assert disc is not None and ship is not None and fees is not None and cred is not None and tax is not None
        expected_excl = sub - disc + ship + fees + tax + cred
        expected_incl = sub - disc + ship + fees + cred  # Tax already inside displayed_subtotal

        if record.tax_mode == TaxMode.MIXED:
            # Never force universal formula on mixed inclusive/exclusive tax structures
            issues.append(
                ValidationIssueOut(
                    rule_code="TAX_MODE_AMBIGUOUS",
                    severity=IssueSeverity.WARNING,
                    field_name="tax_mode",
                    message="Mixed tax structure detected; manual review required instead of assuming a single total formula.",
                )
            )
        elif record.tax_mode == TaxMode.EXCLUSIVE:
            delta = abs(expected_excl - record.total)
            if delta > pct_tol:
                issues.append(
                    ValidationIssueOut(
                        rule_code="TOTAL_ARITHMETIC_MISMATCH",
                        severity=IssueSeverity.ERROR,
                        field_name="total",
                        message=(
                            f"Tax-exclusive total mismatch: expected {expected_excl} "
                            f"(subtotal {sub} - disc {disc} + ship {ship} + fees {fees} + tax {tax} + adj {cred}), got {record.total}."
                        ),
                        details_json={"expected": str(expected_excl), "actual": str(record.total), "delta": str(delta)},
                    )
                )
            elif delta > Decimal("0"):
                issues.append(
                    ValidationIssueOut(
                        rule_code="ROUNDING_TOLERANCE_APPLIED",
                        severity=IssueSeverity.INFO,
                        field_name="total",
                        message=f"Total within rounding tolerance ({delta}).",
                    )
                )
        elif record.tax_mode == TaxMode.INCLUSIVE:
            delta = abs(expected_incl - record.total)
            if delta > pct_tol:
                issues.append(
                    ValidationIssueOut(
                        rule_code="TOTAL_ARITHMETIC_MISMATCH",
                        severity=IssueSeverity.ERROR,
                        field_name="total",
                        message=(
                            f"Tax-inclusive total mismatch: expected {expected_incl} "
                            f"(gross_subtotal {sub} - disc {disc} + ship {ship} + fees {fees} + adj {cred}), got {record.total}."
                        ),
                        details_json={"expected": str(expected_incl), "actual": str(record.total), "delta": str(delta)},
                    )
                )
            if record.net_subtotal is not None:
                net_delta = abs((record.net_subtotal + tax) - sub)
                if net_delta > exact_tol:
                    issues.append(
                        ValidationIssueOut(
                            rule_code="NET_SUBTOTAL_TAX_MISMATCH",
                            severity=IssueSeverity.ERROR,
                            field_name="net_subtotal",
                            message=f"Net subtotal ({record.net_subtotal}) + included tax ({tax}) != displayed gross subtotal ({sub}).",
                        )
                    )
        else:
            # TaxMode.UNKNOWN: evaluate both carefully
            delta_excl = abs(expected_excl - record.total)
            delta_incl = abs(expected_incl - record.total)
            if delta_excl <= pct_tol and delta_incl > pct_tol:
                pass  # Consistent as exclusive
            elif delta_incl <= pct_tol and delta_excl > pct_tol and tax > Decimal("0"):
                issues.append(
                    ValidationIssueOut(
                        rule_code="TAX_INCLUSIVE_INFERRED",
                        severity=IssueSeverity.WARNING,
                        field_name="tax_mode",
                        message="Total reconciles under tax-inclusive pricing (subtotal already includes tax); confirm tax_mode.",
                    )
                )
            elif delta_excl <= pct_tol and delta_incl <= pct_tol:
                if tax > Decimal("0"):
                    issues.append(
                        ValidationIssueOut(
                            rule_code="TAX_MODE_AMBIGUOUS",
                            severity=IssueSeverity.WARNING,
                            field_name="tax_mode",
                            message="Tax mode could not be uniquely determined; manual verification recommended.",
                        )
                    )
            else:
                issues.append(
                    ValidationIssueOut(
                        rule_code="TOTAL_ARITHMETIC_MISMATCH",
                        severity=IssueSeverity.ERROR,
                        field_name="total",
                        message=(
                            f"Total ({record.total}) matches neither tax-exclusive ({expected_excl}) "
                            f"nor tax-inclusive ({expected_incl}) calculation."
                        ),
                    )
                )

        # Line items vs displayed subtotal check (only when line_tax_mode isn't contradictory)
        if lines_complete and record.line_tax_mode != LineTaxMode.UNKNOWN or (lines_complete and record.tax_mode != TaxMode.MIXED):
            delta_lines_sub = abs(line_sum - sub)
            delta_lines_after_disc = abs((line_sum - disc) - sub)
            if delta_lines_sub > pct_tol and delta_lines_after_disc > pct_tol:
                issues.append(
                    ValidationIssueOut(
                        rule_code="LINE_ITEMS_SUBTOTAL_MISMATCH",
                        severity=IssueSeverity.ERROR,
                        field_name="line_items",
                        message=f"Sum of line items ({line_sum}) does not match displayed subtotal ({sub}).",
                        details_json={"line_sum": str(line_sum), "displayed_subtotal": str(sub)},
                    )
                )

    # Composite key + fuzzy date/amount duplicate detection
    for rec_id, norm_sup, norm_inv, inv_date, other_total in existing_records:
        if current_record_id and rec_id == current_record_id:
            continue
        if (
            record.normalized_invoice_number
            and norm_inv == record.normalized_invoice_number
            and record.normalized_supplier
            and norm_sup == record.normalized_supplier
        ):
            issues.append(
                ValidationIssueOut(
                    rule_code="DUPLICATE_INVOICE",
                    severity=IssueSeverity.ERROR,
                    field_name="invoice_number",
                    message=f"Duplicate invoice detected matching supplier '{record.supplier_name}' and invoice '{record.invoice_number}'.",
                    details_json={"duplicate_record_id": rec_id},
                )
            )
            break
        if (
            record.normalized_supplier
            and norm_sup == record.normalized_supplier
            and record.invoice_date
            and inv_date == record.invoice_date
            and record.total is not None
            and other_total is not None
            and abs(record.total - other_total) <= exact_tol
        ):
            issues.append(
                ValidationIssueOut(
                    rule_code="NEAR_DUPLICATE_INVOICE",
                    severity=IssueSeverity.WARNING,
                    field_name="total",
                    message="Near-duplicate invoice: same supplier, date, and total with different/missing invoice number.",
                    details_json={"candidate_record_id": rec_id},
                )
            )
            break

    return issues
