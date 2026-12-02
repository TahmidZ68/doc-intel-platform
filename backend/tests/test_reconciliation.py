from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.financial.reconciliation import ReconcileRecordInput, reconcile_record_sets
from app.schemas.financial import NormalizedFinancialRecord, NormalizedLineItem


def test_reconciliation_catches_tax_mismatch_even_when_total_matches():
    pdf_rec = ReconcileRecordInput(
        record_id="r1",
        document_id="d1",
        version_id="v1",
        filename="invoice.pdf",
        record=NormalizedFinancialRecord(
            source_location="pages_1",
            invoice_number="INV-2026-014",
            normalized_invoice_number="INV2026014",
            invoice_date=date(2026, 3, 14),
            supplier_name="Acme Corporation Ltd",
            normalized_supplier="acme",
            currency="USD",
            displayed_subtotal=Decimal("1000.00"),
            tax_amount=Decimal("150.00"),
            total=Decimal("1150.00"),
            line_items=[
                NormalizedLineItem(line_index=0, description="Cloud Hosting", quantity=Decimal("1"), unit_price=Decimal("1000.00"), line_total=Decimal("1000.00")),
            ],
        ),
    )
    excel_rec = ReconcileRecordInput(
        record_id="r2",
        document_id="d2",
        version_id="v2",
        filename="ledger.xlsx",
        record=NormalizedFinancialRecord(
            source_location="Invoices:row_28",
            invoice_number="INV-2026-014",
            normalized_invoice_number="INV2026014",
            invoice_date=date(2026, 3, 14),
            supplier_name="Acme Corp",
            normalized_supplier="acme",
            currency="USD",
            displayed_subtotal=Decimal("1030.00"),
            tax_amount=Decimal("120.00"),
            total=Decimal("1150.00"),
            line_items=[
                NormalizedLineItem(line_index=0, description="Cloud Hosting", quantity=Decimal("1"), unit_price=Decimal("1030.00"), line_total=Decimal("1030.00")),
            ],
        ),
    )

    out = reconcile_record_sets([pdf_rec], [excel_rec], algorithm_version="recon_v1.0")
    assert out["summary"]["discrepancies"] == 1
    assert out["summary"]["exact_matches"] == 0
    finding = out["findings"][0]
    assert finding["match_status"] == "DISCREPANCY"
    assert "totals match" in finding["explanation"].lower()
    diff_fields = {d["field"] for d in finding["field_diffs_json"]}
    assert "displayed_subtotal" in diff_fields
    assert "tax_amount" in diff_fields
    assert finding["source_version_id"] == "v1"
    assert finding["target_version_id"] == "v2"


def test_reconciliation_unmatched_and_currency_mismatch_and_partial_lines():
    src_a = ReconcileRecordInput(
        record_id="sa",
        document_id="da",
        version_id="va",
        filename="a.pdf",
        record=NormalizedFinancialRecord(
            source_location="page_1",
            invoice_number="INV-CUR-1",
            normalized_invoice_number="INVCUR1",
            invoice_date=date(2026, 4, 1),
            supplier_name="Global Co",
            normalized_supplier="global",
            currency="USD",
            displayed_subtotal=Decimal("100.00"),
            tax_amount=Decimal("10.00"),
            total=Decimal("110.00"),
            line_items=[
                NormalizedLineItem(line_index=0, description="License", quantity=Decimal("1"), unit_price=Decimal("100.00"), line_total=Decimal("100.00")),
                NormalizedLineItem(line_index=1, description="Onboarding", quantity=Decimal("1"), unit_price=Decimal("0.00"), line_total=Decimal("0.00")),
            ],
        ),
    )
    src_b = ReconcileRecordInput(
        record_id="sb",
        document_id="da",
        version_id="va",
        filename="a.pdf",
        record=NormalizedFinancialRecord(
            source_location="page_2",
            invoice_number="INV-EXTRA-999",
            normalized_invoice_number="INVEXTRA999",
            supplier_name="Global Co",
            normalized_supplier="global",
            currency="USD",
            total=Decimal("50.00"),
        ),
    )
    tgt_a = ReconcileRecordInput(
        record_id="ta",
        document_id="db",
        version_id="vb",
        filename="b.csv",
        record=NormalizedFinancialRecord(
            source_location="csv:row_2",
            invoice_number="INV-CUR-1",
            normalized_invoice_number="INVCUR1",
            invoice_date=date(2026, 4, 1),
            supplier_name="Global Co",
            normalized_supplier="global",
            currency="EUR",
            displayed_subtotal=Decimal("100.00"),
            tax_amount=Decimal("10.00"),
            total=Decimal("110.00"),
            line_items=[
                NormalizedLineItem(line_index=0, description="License", quantity=Decimal("1"), unit_price=Decimal("100.00"), line_total=Decimal("100.00")),
            ],
        ),
    )

    out = reconcile_record_sets([src_a, src_b], [tgt_a], algorithm_version="recon_v1.0")
    assert out["summary"]["source_count"] == 2
    assert out["summary"]["target_count"] == 1
    assert out["summary"]["discrepancies"] == 1
    assert out["summary"]["missing_in_target"] == 1
    statuses = {f["match_status"] for f in out["findings"]}
    assert "DISCREPANCY" in statuses
    assert "MISSING_IN_TARGET" in statuses
    disc = next(f for f in out["findings"] if f["match_status"] == "DISCREPANCY")
    diff_fields = {d["field"] for d in disc["field_diffs_json"]}
    assert "currency" in diff_fields
    assert "line_items.count" in diff_fields
