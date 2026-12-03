from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.financial.validator import validate_financial_record
from app.schemas.common import ComponentPresence, IssueSeverity, LineTaxMode, TaxMode
from app.schemas.financial import NormalizedFinancialRecord, NormalizedLineItem


def test_tax_exclusive_with_discount_shipping_fees_and_credit():
    # 1000 - 100 (disc) + 50 (ship) + 25 (fee) + 90 (tax) - 40 (credit) = 1025
    rec = NormalizedFinancialRecord(
        source_location="page_1",
        invoice_number="INV-100",
        normalized_invoice_number="INV100",
        invoice_date=date(2026, 3, 1),
        supplier_name="Acme Corp",
        normalized_supplier="acme",
        currency="USD",
        displayed_subtotal=Decimal("1000.00"),
        invoice_discount_amount=Decimal("100.00"),
        shipping_amount=Decimal("50.00"),
        additional_fees=Decimal("25.00"),
        credit_or_adjustment=Decimal("-40.00"),
        tax_amount=Decimal("90.00"),
        tax_mode=TaxMode.EXCLUSIVE,
        line_tax_mode=LineTaxMode.TAX_EXCLUSIVE,
        total=Decimal("1025.00"),
        line_items=[
            NormalizedLineItem(line_index=0, description="Item A", quantity=Decimal("10"), unit_price=Decimal("100.00"), line_total=Decimal("1000.00"))
        ],
    )
    issues = validate_financial_record(rec)
    assert not any(i.severity == IssueSeverity.ERROR for i in issues)


def test_tax_inclusive_does_not_double_add_vat():
    # Subtotal (including VAT): 1150, VAT included: 150, Shipping: 50, Total: 1200
    rec = NormalizedFinancialRecord(
        source_location="page_1",
        invoice_number="INV-INCL-1",
        normalized_invoice_number="INVINCL1",
        invoice_date=date(2026, 3, 2),
        supplier_name="EuroVendor GmbH",
        normalized_supplier="eurovendor",
        currency="EUR",
        displayed_subtotal=Decimal("1150.00"),
        net_subtotal=Decimal("1000.00"),
        shipping_amount=Decimal("50.00"),
        tax_amount=Decimal("150.00"),
        tax_mode=TaxMode.INCLUSIVE,
        line_tax_mode=LineTaxMode.TAX_INCLUSIVE,
        total=Decimal("1200.00"),
        line_items=[
            NormalizedLineItem(line_index=0, description="Service (incl VAT)", line_total=Decimal("1150.00"))
        ],
    )
    issues = validate_financial_record(rec)
    assert not any(i.severity == IssueSeverity.ERROR for i in issues)


def test_uncertain_component_emits_insufficient_not_mismatch():
    rec = NormalizedFinancialRecord(
        source_location="page_1",
        invoice_number="INV-UNC-1",
        normalized_invoice_number="INVUNC1",
        invoice_date=date(2026, 3, 2),
        supplier_name="Test Co",
        normalized_supplier="test",
        currency="USD",
        displayed_subtotal=Decimal("500.00"),
        tax_amount=None,
        tax_mode=TaxMode.EXCLUSIVE,
        total=Decimal("550.00"),
        component_states={"tax_amount": ComponentPresence.UNCERTAIN},
    )
    issues = validate_financial_record(rec)
    codes = {i.rule_code for i in issues}
    assert "INSUFFICIENT_FINANCIAL_COMPONENTS" in codes
    assert "TOTAL_ARITHMETIC_MISMATCH" not in codes


def test_mixed_tax_mode_flags_ambiguity_instead_of_universal_formula():
    rec = NormalizedFinancialRecord(
        source_location="page_1",
        invoice_number="INV-MIX-1",
        normalized_invoice_number="INVMIX1",
        invoice_date=date(2026, 3, 2),
        supplier_name="Mixed Co",
        normalized_supplier="mixed",
        currency="USD",
        displayed_subtotal=Decimal("500.00"),
        tax_amount=Decimal("25.00"),
        tax_mode=TaxMode.MIXED,
        total=Decimal("510.00"),
    )
    issues = validate_financial_record(rec)
    assert any(i.rule_code == "TAX_MODE_AMBIGUOUS" for i in issues)
    assert not any(i.rule_code == "TOTAL_ARITHMETIC_MISMATCH" for i in issues)


def test_currency_specific_precision_jpy_zero_decimals():
    rec = NormalizedFinancialRecord(
        source_location="page_1",
        invoice_number="INV-JPY-1",
        normalized_invoice_number="INVJPY1",
        invoice_date=date(2026, 3, 2),
        supplier_name="Tokyo Corp",
        normalized_supplier="tokyo",
        currency="JPY",
        displayed_subtotal=Decimal("1000"),
        tax_amount=Decimal("100"),
        tax_mode=TaxMode.EXCLUSIVE,
        total=Decimal("1101"),  # Within 2 JPY quantum tolerance
    )
    issues = validate_financial_record(rec)
    assert not any(i.severity == IssueSeverity.ERROR for i in issues)


def test_zero_confirmed_vs_missing_and_negative_credit_note():
    zero_rec = NormalizedFinancialRecord(
        source_location="page_1",
        invoice_number="INV-ZERO-1",
        normalized_invoice_number="INVZERO1",
        invoice_date=date(2026, 3, 5),
        supplier_name="Zero Fee Co",
        normalized_supplier="zerofee",
        currency="USD",
        displayed_subtotal=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        tax_mode=TaxMode.EXCLUSIVE,
        total=Decimal("0.00"),
        component_states={
            "displayed_subtotal": ComponentPresence.ZERO_CONFIRMED,
            "tax_amount": ComponentPresence.ZERO_CONFIRMED,
            "total": ComponentPresence.ZERO_CONFIRMED,
        },
    )
    zero_issues = validate_financial_record(zero_rec)
    assert not any(i.severity == IssueSeverity.ERROR for i in zero_issues)

    credit_note = NormalizedFinancialRecord(
        source_location="page_1",
        record_subtype="INVOICE",
        is_credit_note=True,
        invoice_number="CN-2026-88",
        normalized_invoice_number="CN202688",
        invoice_date=date(2026, 3, 6),
        supplier_name="Credit Vendor Ltd",
        normalized_supplier="creditvendor",
        currency="USD",
        displayed_subtotal=Decimal("-200.00"),
        tax_amount=Decimal("-20.00"),
        tax_mode=TaxMode.EXCLUSIVE,
        total=Decimal("-220.00"),
    )
    cn_issues = validate_financial_record(credit_note)
    assert not any(i.severity == IssueSeverity.ERROR for i in cn_issues)


def test_line_item_arithmetic_mismatch_and_valid_line_discount():
    rec = NormalizedFinancialRecord(
        source_location="page_1",
        invoice_number="INV-LINE-CHK-1",
        normalized_invoice_number="INVLINECHK1",
        invoice_date=date(2026, 4, 15),
        supplier_name="LineCheck Co",
        normalized_supplier="linecheck",
        currency="USD",
        displayed_subtotal=Decimal("300.00"),
        tax_amount=Decimal("30.00"),
        tax_mode=TaxMode.EXCLUSIVE,
        total=Decimal("330.00"),
        line_items=[
            NormalizedLineItem(
                line_index=0,
                description="Valid discounted line",
                quantity=Decimal("2"),
                unit_price=Decimal("100.00"),
                line_discount_amount=Decimal("20.00"),
                line_total=Decimal("180.00"),
            ),
            NormalizedLineItem(
                line_index=1,
                description="Broken qty*price line",
                quantity=Decimal("3"),
                unit_price=Decimal("50.00"),
                line_total=Decimal("120.00"),  # should be 150.00
            ),
        ],
    )
    issues = validate_financial_record(rec)
    line_errs = [i for i in issues if i.rule_code == "LINE_ITEM_ARITHMETIC_MISMATCH"]
    assert len(line_errs) == 1
    assert line_errs[0].field_name == "line_items[1]"
