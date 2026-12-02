from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas
import io
import pandas as pd


def _make_invoice_pdf_bytes(
    inv_no: str = "INV-2026-001",
    supplier: str = "Acme Supplies Ltd",
    subtotal: str = "1000.00",
    tax: str = "100.00",
    total: str = "1100.00",
) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 760, supplier)
    c.drawString(72, 740, f"Invoice Number: {inv_no}")
    c.drawString(72, 720, "Invoice Date: 2026-03-10")
    c.drawString(72, 700, "Bill To: Global Retail Inc")
    c.drawString(72, 680, "Currency: USD")
    c.drawString(72, 640, "Widget A | 10 | 100.00 | 1000.00")
    c.drawString(72, 600, f"Subtotal: {subtotal}")
    c.drawString(72, 580, f"Tax: {tax}")
    c.drawString(72, 560, f"Total: {total}")
    c.showPage()
    c.save()
    return buf.getvalue()


def _make_excel_bytes(inv_no: str = "INV-2026-001", subtotal: float = 1000.0, tax: float = 120.0, total: float = 1120.0) -> bytes:
    df = pd.DataFrame(
        [
            {
                "Invoice No": inv_no,
                "Invoice Date": "2026-03-10",
                "Supplier": "Acme Supplies",
                "Customer": "Global Retail Inc",
                "Currency": "USD",
                "Subtotal": subtotal,
                "Tax": tax,
                "Total": total,
            }
        ]
    )
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="Invoices", index=False)
    return buf.getvalue()


def test_vertical_slice_upload_extract_validate_correct_reconcile_reprocess(test_env):
    client: TestClient
    client, _, _ = test_env

    # 1. Capabilities check stays alive even without Tesseract installed locally
    cap = client.get("/api/v1/health/capabilities")
    assert cap.status_code == 200
    assert cap.json()["core_status"] == "ok"

    # 2. Upload PDF (with intentional total mismatch so validation flags it) + Excel
    pdf_bytes = _make_invoice_pdf_bytes(inv_no="INV-2026-001", subtotal="1000.00", tax="100.00", total="1150.00")
    xlsx_bytes = _make_excel_bytes(inv_no="INV-2026-001", subtotal=1000.0, tax=100.0, total=1100.0)

    up = client.post(
        "/api/v1/documents/upload",
        files=[
            ("files", ("inv1.pdf", pdf_bytes, "application/pdf")),
            ("files", ("ledger.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
        ],
    )
    assert up.status_code == 202
    uploaded = up.json()["uploaded"]
    assert len(uploaded) == 2
    assert all(item["accepted"] for item in uploaded)
    pdf_doc_id = uploaded[0]["document_id"]
    pdf_job_id = uploaded[0]["job_id"]
    xlsx_doc_id = uploaded[1]["document_id"]

    # 3. Inspect PDF detail + financial record + write-once evidence
    detail = client.get(f"/api/v1/documents/{pdf_doc_id}").json()
    assert detail["document"]["status"] == "COMPLETED"
    assert len(detail["financial_records"]) == 1
    fin_id = detail["financial_records"][0]["id"]
    assert detail["financial_records"][0]["needs_review"] is True

    fin_detail = client.get(f"/api/v1/financial-records/{fin_id}").json()
    assert any(iss["rule_code"] == "TOTAL_ARITHMETIC_MISMATCH" for iss in fin_detail["validation_issues"])
    # Check missing field handling (shipping_amount was not present -> MISSING, not invented)
    shipping_ev = next(e for e in fin_detail["derived_evidence"] if e["field_path"] == "shipping_amount")
    assert shipping_ev["original_verification_status"] == "MISSING"
    assert shipping_ev["original_text"] is None

    # 4. Human correction on total + line item edit -> preserves immutable evidence, updates projection
    corr_resp = client.patch(
        f"/api/v1/financial-records/{fin_id}/correct",
        json={
            "header_updates": {"total": "1100.00"},
            "reason": "OCR/typo fix confirmed against total",
            "corrected_by": "qa_reviewer",
        },
    )
    assert corr_resp.status_code == 200
    assert corr_resp.json()["needs_review"] is False

    fin_after = client.get(f"/api/v1/financial-records/{fin_id}").json()
    total_ev = next(e for e in fin_after["derived_evidence"] if e["field_path"] == "total")
    assert total_ev["original_verification_status"] == "GROUNDED_EXACT"
    assert total_ev["effective_verification_status"] == "HUMAN_CORRECTED"
    assert total_ev["effective_value"] == "1100.00"
    assert len(fin_after["manual_corrections"]) == 1
    assert len(fin_after["audit_history"]) >= 1

    # 5. Reconcile PDF vs Excel -> exact match after correction, with version_ids recorded
    recon = client.post(
        "/api/v1/reconcile",
        json={"mode": "PDF_TO_EXCEL", "source_document_ids": [pdf_doc_id], "target_document_ids": [xlsx_doc_id]},
    )
    assert recon.status_code == 200
    rdata = recon.json()
    assert rdata["summary"]["exact_matches"] == 1
    assert len(rdata["source_version_ids"]) == 1
    assert len(rdata["target_version_ids"]) == 1

    # 6. Search + Metadata Filters + Grounded Ask (and INSUFFICIENT_EVIDENCE check)
    srch = client.get("/api/v1/search", params={"q": "Widget A"})
    assert srch.status_code == 200
    assert len(srch.json()["results"]) >= 1

    srch_filtered_ok = client.get(
        "/api/v1/search",
        params={
            "q": "Widget A",
            "invoice_number": "INV-2026-001",
            "date_from": "2026-03-01",
            "date_to": "2026-03-31",
            "min_amount": 1000,
            "max_amount": 1500,
        },
    )
    assert srch_filtered_ok.status_code == 200
    assert len(srch_filtered_ok.json()["results"]) >= 1

    srch_filtered_none = client.get(
        "/api/v1/search",
        params={"q": "Widget A", "min_amount": 50000},
    )
    assert srch_filtered_none.status_code == 200
    assert srch_filtered_none.json()["results"] == []

    ask_ok = client.post("/api/v1/search/ask", json={"question": "What is the total amount across invoices?"})
    assert ask_ok.status_code == 200
    assert ask_ok.json()["status"] == "ANSWERED"

    ask_empty = client.post("/api/v1/search/ask", json={"question": "Zygote quantum flux capacitor price?"})
    assert ask_empty.status_code == 200
    assert ask_empty.json()["status"] == "INSUFFICIENT_EVIDENCE"

    # 7. Reprocess creates version 2 without deleting version 1
    rep = client.post(f"/api/v1/jobs/{pdf_job_id}/reprocess")
    assert rep.status_code == 202
    assert rep.json()["new_version_number"] == 2
    detail_v2 = client.get(f"/api/v1/documents/{pdf_doc_id}").json()
    assert len(detail_v2["versions"]) == 2
