from __future__ import annotations

from app.schemas.common import ExtractionMethod, MissingReason, VerificationStatus
from app.schemas.financial import ExtractedInvoiceLLM
from app.schemas.universal import PageContent
from app.universal.evidence import build_invoice_evidence
from app.universal.segmentation import segment_pages


def test_segmentation_splits_confident_invoices_and_flags_ambiguous_boundary():
    p1 = PageContent(
        page_index=0,
        page_or_sheet_ref="page_1",
        extraction_route="DIGITAL",
        raw_text="Acme Corp\nPage 1 of 1\nInvoice Number: INV-101\nTotal: 500.00",
        normalized_text="Acme Corp\nPage 1 of 1\nInvoice Number: INV-101\nTotal: 500.00",
    )
    p2 = PageContent(
        page_index=1,
        page_or_sheet_ref="page_2",
        extraction_route="DIGITAL",
        raw_text="Beta Supplies\nPage 1 of 1\nInvoice Number: INV-202\nTotal: 900.00",
        normalized_text="Beta Supplies\nPage 1 of 1\nInvoice Number: INV-202\nTotal: 900.00",
    )
    # Ambiguous transition: no explicit invoice ID change, slight header change only
    p3 = PageContent(
        page_index=2,
        page_or_sheet_ref="page_3",
        extraction_route="DIGITAL",
        raw_text="Page 1 of 2\nAdditional Details Section\nItem B 200.00",
        normalized_text="Page 1 of 2\nAdditional Details Section\nItem B 200.00",
    )

    segs = segment_pages([p1, p2, p3])
    assert len(segs) == 2
    assert segs[0].page_indices == [0]
    assert segs[0].boundary_status == "CLEAR"
    assert segs[1].page_indices == [1, 2]
    assert segs[1].boundary_status == "AMBIGUOUS_SEGMENT_BOUNDARY"


def test_evidence_marks_missing_and_ungrounded_deterministically():
    p1 = PageContent(
        page_index=0,
        page_or_sheet_ref="page_1",
        extraction_route="DIGITAL",
        raw_text="Acme Corp\nInvoice No: INV-77\nTotal: 250.00 USD",
        normalized_text="Acme Corp\nInvoice No: INV-77\nTotal: 250.00 USD",
    )
    extracted = ExtractedInvoiceLLM(
        invoice_number="INV-77",
        supplier_name="Acme Corp",
        total="250.00",
        currency="USD",
        tax_amount=None,
        customer_name="Hallucinated Buyer LLC",
        missing_reasons={"tax_amount": MissingReason.NOT_PRESENT_IN_SOURCE},
        evidence_quotes={"invoice_number": "INV-77", "supplier_name": "Acme Corp", "total": "250.00"},
    )
    ev = build_invoice_evidence(
        extracted=extracted,
        normalized_values={"invoice_number": "INV-77", "supplier_name": "Acme Corp", "total": "250.00", "currency": "USD", "customer_name": "Hallucinated Buyer LLC"},
        pages=[p1],
        extraction_method=ExtractionMethod.DIGITAL_PDF,
        model_or_parser_version="test_v1",
    )
    by_field = {e.field_path: e for e in ev}
    assert by_field["invoice_number"].verification_status == VerificationStatus.GROUNDED_EXACT
    assert by_field["tax_amount"].verification_status == VerificationStatus.MISSING
    assert by_field["tax_amount"].original_text is None
    assert by_field["tax_amount"].missing_reason == MissingReason.NOT_PRESENT_IN_SOURCE
    assert by_field["customer_name"].verification_status == VerificationStatus.UNGROUNDED
