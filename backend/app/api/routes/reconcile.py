from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Document, FinancialRecord, ReconciliationFinding, ReconciliationRun
from app.db.session import get_db
from app.financial.reconciliation import ReconcileRecordInput, reconcile_record_sets
from app.platform.audit import append_audit_log
from app.platform.corrections import record_to_normalized
from app.schemas.financial import ReconcileRequest

router = APIRouter(prefix="/api/v1/reconcile", tags=["Reconciliation"])


class FindingPatchRequest(BaseModel):
    review_status: str  # OPEN | RESOLVED | DISMISSED
    actor: str = "reviewer"


def _load_active_inputs(db: Session, doc_ids: list[str]) -> tuple[list[ReconcileRecordInput], list[str]]:
    docs = db.execute(select(Document).where(Document.id.in_(doc_ids))).scalars().all()
    doc_map = {d.id: d for d in docs}
    version_ids: list[str] = []
    inputs: list[ReconcileRecordInput] = []

    for did in doc_ids:
        doc = doc_map.get(did)
        if not doc or not doc.active_version_id:
            continue
        version_ids.append(doc.active_version_id)
        recs = db.execute(
            select(FinancialRecord).where(
                FinancialRecord.document_id == doc.id,
                FinancialRecord.version_id == doc.active_version_id,
            )
        ).scalars().all()
        for r in recs:
            inputs.append(
                ReconcileRecordInput(
                    record_id=r.id,
                    document_id=doc.id,
                    version_id=r.version_id,
                    filename=doc.filename,
                    record=record_to_normalized(r),
                )
            )
    return inputs, version_ids


@router.post("")
def run_reconciliation(payload: ReconcileRequest, db: Session = Depends(get_db)):
    cfg = get_settings()
    src_inputs, src_ver_ids = _load_active_inputs(db, payload.source_document_ids)
    tgt_inputs, tgt_ver_ids = _load_active_inputs(db, payload.target_document_ids)

    if not src_inputs or not tgt_inputs:
        raise HTTPException(
            status_code=400,
            detail="Both source_document_ids and target_document_ids must resolve to active financial records.",
        )

    result = reconcile_record_sets(
        src_inputs,
        tgt_inputs,
        algorithm_version=cfg.reconciliation_algorithm_version,
    )

    run = ReconciliationRun(
        mode=payload.mode,
        algorithm_version=cfg.reconciliation_algorithm_version,
        source_document_ids=payload.source_document_ids,
        target_document_ids=payload.target_document_ids,
        source_version_ids=src_ver_ids,
        target_version_ids=tgt_ver_ids,
        summary_json=result["summary"],
    )
    db.add(run)
    db.flush()

    for f in result["findings"]:
        db.add(
            ReconciliationFinding(
                run_id=run.id,
                source_record_id=f["source_record_id"],
                target_record_id=f["target_record_id"],
                source_version_id=f["source_version_id"],
                target_version_id=f["target_version_id"],
                algorithm_version=f["algorithm_version"],
                match_status=f["match_status"],
                match_method=f["match_method"],
                match_score=f["match_score"],
                matched_invoice_number=f["matched_invoice_number"],
                field_diffs_json=f["field_diffs_json"],
                evidence_json=f["evidence_json"],
                explanation=f["explanation"],
                review_status="OPEN",
            )
        )

    append_audit_log(
        db,
        entity_type="reconciliation_run",
        entity_id=run.id,
        action="RECONCILED",
        actor="api",
        after_json={"mode": run.mode, "summary": result["summary"]},
    )
    db.commit()
    return get_reconciliation_run(run.id, db)


@router.get("")
def list_reconciliation_runs(limit: int = 20, db: Session = Depends(get_db)):
    runs = db.execute(select(ReconciliationRun).order_by(ReconciliationRun.created_at.desc()).limit(limit)).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "mode": r.mode,
                "algorithm_version": r.algorithm_version,
                "source_document_ids": r.source_document_ids,
                "target_document_ids": r.target_document_ids,
                "source_version_ids": r.source_version_ids,
                "target_version_ids": r.target_version_ids,
                "summary": r.summary_json,
                "created_at": r.created_at.isoformat(),
            }
            for r in runs
        ]
    }


@router.get("/{run_id}")
def get_reconciliation_run(run_id: str, db: Session = Depends(get_db)):
    run = db.get(ReconciliationRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Reconciliation run not found")
    return {
        "id": run.id,
        "mode": run.mode,
        "algorithm_version": run.algorithm_version,
        "source_document_ids": run.source_document_ids,
        "target_document_ids": run.target_document_ids,
        "source_version_ids": run.source_version_ids,
        "target_version_ids": run.target_version_ids,
        "summary": run.summary_json,
        "created_at": run.created_at.isoformat(),
        "findings": [
            {
                "id": f.id,
                "source_record_id": f.source_record_id,
                "target_record_id": f.target_record_id,
                "source_version_id": f.source_version_id,
                "target_version_id": f.target_version_id,
                "algorithm_version": f.algorithm_version,
                "match_status": f.match_status,
                "match_method": f.match_method,
                "match_score": f.match_score,
                "matched_invoice_number": f.matched_invoice_number,
                "field_diffs": f.field_diffs_json,
                "evidence": f.evidence_json,
                "explanation": f.explanation,
                "review_status": f.review_status,
            }
            for f in run.findings
        ],
    }


@router.patch("/findings/{finding_id}")
def update_finding_status(finding_id: str, payload: FindingPatchRequest, db: Session = Depends(get_db)):
    finding = db.get(ReconciliationFinding, finding_id)
    if not finding:
        raise HTTPException(status_code=404, detail="Finding not found")
    if payload.review_status not in {"OPEN", "RESOLVED", "DISMISSED"}:
        raise HTTPException(status_code=400, detail="Invalid review_status")
    prev = finding.review_status
    finding.review_status = payload.review_status
    append_audit_log(
        db,
        entity_type="reconciliation_finding",
        entity_id=finding.id,
        action="FINDING_STATUS_UPDATED",
        actor=payload.actor,
        before_json={"review_status": prev},
        after_json={"review_status": finding.review_status},
    )
    db.commit()
    return {"id": finding.id, "review_status": finding.review_status}
