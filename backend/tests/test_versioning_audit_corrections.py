from __future__ import annotations

import io
from reportlab.pdfgen import canvas
from sqlalchemy import select

from app.db.models import AuditLog, Document, DocumentChunk, ExtractionEvidence, FinancialRecord, ManualCorrection


def _sample_pdf() -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 760, "Beta Tech Ltd")
    c.drawString(72, 740, "Invoice Number: INV-VER-10")
    c.drawString(72, 720, "Invoice Date: 2026-04-01")
    c.drawString(72, 700, "Currency: USD")
    c.drawString(72, 660, "Cloud Compute | 2 | 100.00 | 200.00")
    c.drawString(72, 620, "Subtotal: 200.00")
    c.drawString(72, 600, "Tax: 20.00")
    c.drawString(72, 580, "Total: 220.00")
    c.showPage()
    c.save()
    return buf.getvalue()


def test_line_item_corrections_and_active_version_search(test_env):
    client, SessionLocal, _ = test_env

    up = client.post(
        "/api/v1/documents/upload",
        files=[("files", ("ver_test.pdf", _sample_pdf(), "application/pdf"))],
    )
    assert up.status_code == 202
    doc_id = up.json()["uploaded"][0]["document_id"]
    job_id = up.json()["uploaded"][0]["job_id"]

    doc_detail = client.get(f"/api/v1/documents/{doc_id}").json()
    v1_id = doc_detail["document"]["active_version_id"]
    fin_id = doc_detail["financial_records"][0]["id"]

    fin_detail = client.get(f"/api/v1/financial-records/{fin_id}").json()
    line_id = fin_detail["line_items"][0]["id"]

    # Nested line item update + add line + header total update
    patch_resp = client.patch(
        f"/api/v1/financial-records/{fin_id}/correct",
        json={
            "header_updates": {"displayed_subtotal": "300.00", "total": "320.00"},
            "line_item_patches": [
                {"action": "UPDATE_LINE", "line_item_id": line_id, "quantity": "2", "unit_price": "100.00", "line_total": "200.00"},
                {"action": "ADD_LINE", "description": "Support Fee", "quantity": "1", "unit_price": "100.00", "line_total": "100.00"},
            ],
            "reason": "Added missing support line",
            "corrected_by": "senior_auditor",
        },
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["needs_review"] is False

    # Verify original write-once extraction_evidence remained untouched while manual_corrections captured edits
    with SessionLocal() as db:
        ev_total = db.execute(
            select(ExtractionEvidence).where(
                ExtractionEvidence.document_id == doc_id,
                ExtractionEvidence.field_path == "total",
            )
        ).scalar_one()
        assert ev_total.verification_status == "GROUNDED_EXACT"
        assert ev_total.normalized_value == "220.00"

        corrs = db.execute(select(ManualCorrection).where(ManualCorrection.financial_record_id == fin_id)).scalars().all()
        assert len(corrs) >= 3

        audits = db.execute(select(AuditLog).order_by(AuditLog.created_at.asc())).scalars().all()
        assert len(audits) >= 3
        # Verify hash chain linkage
        for idx in range(1, len(audits)):
            assert audits[idx].prev_entry_hash == audits[idx - 1].entry_hash

    # Trigger reprocess -> creates version 2 and flips authoritative active_version_id
    rep = client.post(f"/api/v1/jobs/{job_id}/reprocess")
    assert rep.status_code == 202
    v2_id = rep.json()["new_version_id"]
    assert v2_id != v1_id

    doc_v2 = client.get(f"/api/v1/documents/{doc_id}").json()
    assert doc_v2["document"]["active_version_id"] == v2_id
    assert len(doc_v2["versions"]) == 2

    # Active-version search returns ONLY v2 chunks by default
    srch = client.get("/api/v1/search", params={"q": "Cloud Compute"}).json()
    assert len(srch["results"]) >= 1
    assert all(r["version_id"] == v2_id for r in srch["results"])

    # Historical search returns both v1 and v2 chunks when requested
    srch_hist = client.get("/api/v1/search", params={"q": "Cloud Compute", "include_historical": "true"}).json()
    found_versions = {r["version_id"] for r in srch_hist["results"]}
    assert v1_id in found_versions and v2_id in found_versions
