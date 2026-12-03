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

    # Verify tamper-evident audit hash chain via API and detect simulated DB tamper
    verify_ok = client.get("/api/v1/audit-logs/verify").json()
    assert verify_ok["valid"] is True
    assert verify_ok["checked_entries"] >= 3

    from sqlalchemy import text
    with SessionLocal() as db:
        db.execute(text("UPDATE audit_logs SET actor = 'tampered_user'"))
        db.commit()
    verify_bad = client.get("/api/v1/audit-logs/verify").json()
    assert verify_bad["valid"] is False
    assert verify_bad["reason"] == "entry_hash content mismatch"


def test_db_rollback_on_midway_reprocess_failure(test_env, monkeypatch):
    client, SessionLocal, _ = test_env
    up = client.post(
        "/api/v1/documents/upload",
        files=[("files", ("rollback_test.pdf", _sample_pdf(), "application/pdf"))],
    )
    assert up.status_code == 202
    doc_id = up.json()["uploaded"][0]["document_id"]
    job_id = up.json()["uploaded"][0]["job_id"]
    v1_id = client.get(f"/api/v1/documents/{doc_id}").json()["document"]["active_version_id"]

    # Force failure late in pipeline (chunk_text_segments) after FinancialRecord flush before final commit
    import app.workers.pipeline as pipe_mod

    def _boom_chunks(*args, **kwargs):
        raise RuntimeError("Simulated mid-transaction chunking failure")

    monkeypatch.setattr(pipe_mod, "chunk_text_segments", _boom_chunks)
    rep = client.post(f"/api/v1/jobs/{job_id}/reprocess")
    assert rep.status_code == 202
    assert rep.json()["status"] == "FAILED"

    # Authoritative active version must still point cleanly to v1 after rollback, with no orphaned v2 financial record
    doc_after = client.get(f"/api/v1/documents/{doc_id}").json()
    assert doc_after["document"]["active_version_id"] == v1_id
    with SessionLocal() as db:
        recs_for_doc = db.execute(select(FinancialRecord).where(FinancialRecord.document_id == doc_id)).scalars().all()
        assert len(recs_for_doc) == 1
        assert recs_for_doc[0].version_id == v1_id


def test_audit_chain_sequential_tamper_delete_reorder_fork_and_advisory_lock(test_env):
    from datetime import timedelta
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from app.db.base import Base
    from app.platform.audit import append_audit_log, verify_audit_hash_chain
    from app.db.models import utcnow
    import hashlib
    import json

    def _fresh_db():
        eng = create_engine("sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=eng)
        return sessionmaker(bind=eng, autoflush=False, autocommit=False)

    # 1. Valid sequential audit writes
    S1 = _fresh_db()
    with S1() as db:
        a1 = append_audit_log(db, entity_type="doc", entity_id="d1", action="E1")
        db.flush()
        a2 = append_audit_log(db, entity_type="doc", entity_id="d1", action="E2")
        db.flush()
        a3 = append_audit_log(db, entity_type="doc", entity_id="d1", action="E3")
        db.commit()
        res_ok = verify_audit_hash_chain(db)
        assert res_ok["valid"] is True
        assert res_ok["linear_chain_valid"] is True
        assert res_ok["cryptographic_hashes_valid"] is True
        assert res_ok["concurrent_forks"] == 0
        assert res_ok["checked_entries"] == 3

        # 2. Tampered audit entry (payload modified without re-hashing)
        db.execute(text("UPDATE audit_logs SET action = 'TAMPERED' WHERE id = :id"), {"id": a2.id})
        db.commit()
        res_tamper = verify_audit_hash_chain(db)
        assert res_tamper["valid"] is False
        assert res_tamper["cryptographic_hashes_valid"] is False
        assert res_tamper["broken_entry_id"] == a2.id
        assert res_tamper["reason"] == "entry_hash content mismatch"

    # 3. Deleted middle audit entry
    S2 = _fresh_db()
    with S2() as db:
        b1 = append_audit_log(db, entity_type="doc", entity_id="d2", action="STEP1")
        db.flush()
        b2 = append_audit_log(db, entity_type="doc", entity_id="d2", action="STEP2")
        db.flush()
        b3 = append_audit_log(db, entity_type="doc", entity_id="d2", action="STEP3")
        db.commit()
        db.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": b2.id})
        db.commit()
        res_del = verify_audit_hash_chain(db)
        assert res_del["valid"] is False
        assert res_del["linear_chain_valid"] is False
        assert res_del["broken_entry_id"] == b3.id
        assert "Broken prev_entry_hash linkage" in res_del["reason"]

    # 4. Branch fork must NEVER report valid=True
    S3 = _fresh_db()
    with S3() as db:
        c1 = append_audit_log(db, entity_type="doc", entity_id="d3", action="ROOT")
        db.flush()
        c2 = append_audit_log(db, entity_type="doc", entity_id="d3", action="BRANCH_A")
        db.commit()
        now = utcnow()
        fork_payload = json.dumps(
            {
                "prev": c1.entry_hash,
                "entity_type": "doc",
                "entity_id": "d3",
                "version_id": None,
                "action": "BRANCH_B",
                "actor": "system",
                "before": None,
                "after": None,
                "ts": now.isoformat(),
            },
            sort_keys=True,
            default=str,
        )
        fork_hash = hashlib.sha256(fork_payload.encode("utf-8")).hexdigest()
        db.add(
            AuditLog(
                entity_type="doc",
                entity_id="d3",
                action="BRANCH_B",
                actor="system",
                prev_entry_hash=c1.entry_hash,
                entry_hash=fork_hash,
                created_at=now,
            )
        )
        db.commit()
        res_fork = verify_audit_hash_chain(db)
        assert res_fork["valid"] is False
        assert res_fork["linear_chain_valid"] is False
        assert res_fork["cryptographic_hashes_valid"] is True
        assert res_fork["concurrent_forks"] == 1

    # 5. Reordered / timestamp-inverted entries (child timestamp earlier than parent)
    S4 = _fresh_db()
    with S4() as db:
        p = append_audit_log(db, entity_type="doc", entity_id="d4", action="PARENT")
        db.flush()
        earlier = p.created_at - timedelta(seconds=10)
        inv_payload = json.dumps(
            {
                "prev": p.entry_hash,
                "entity_type": "doc",
                "entity_id": "d4",
                "version_id": None,
                "action": "OUT_OF_ORDER_CHILD",
                "actor": "system",
                "before": None,
                "after": None,
                "ts": earlier.isoformat(),
            },
            sort_keys=True,
            default=str,
        )
        db.add(
            AuditLog(
                entity_type="doc",
                entity_id="d4",
                action="OUT_OF_ORDER_CHILD",
                actor="system",
                prev_entry_hash=p.entry_hash,
                entry_hash=hashlib.sha256(inv_payload.encode("utf-8")).hexdigest(),
                created_at=earlier,
            )
        )
        db.commit()
        res_reord = verify_audit_hash_chain(db)
        assert res_reord["valid"] is False
        assert res_reord["linear_chain_valid"] is False
        assert "Timestamp inversion" in res_reord["reason"]

    # 6. PostgreSQL advisory lock guard + sequential verification after concurrent uploads
    from unittest.mock import MagicMock
    executed_sql: list[str] = []
    mock_db = MagicMock()
    mock_db.get_bind.return_value = type("_B", (), {"dialect": type("_D", (), {"name": "postgresql"})()})()
    def _rec_exec(stmt, *a, **kw):
        executed_sql.append(str(stmt))
        r = MagicMock()
        r.scalar_one_or_none.return_value = None
        return r
    mock_db.execute.side_effect = _rec_exec
    append_audit_log(mock_db, entity_type="doc", entity_id="d5", action="PG_LOCK_CHECK")
    assert any("pg_advisory_xact_lock" in s for s in executed_sql)
