from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    AuditLog,
    Document,
    FinancialRecord,
    ProcessingJob,
    ReconciliationFinding,
    ValidationIssue,
)
from app.db.session import get_db

router = APIRouter(prefix="/api/v1", tags=["Monitoring & Audit"])


@router.get("/audit-logs")
def list_audit_logs(
    entity_type: str | None = None,
    entity_id: str | None = None,
    limit: int = Query(default=100, le=500),
    db: Session = Depends(get_db),
):
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc())
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    rows = db.execute(stmt.limit(limit)).scalars().all()
    return {
        "items": [
            {
                "id": a.id,
                "entity_type": a.entity_type,
                "entity_id": a.entity_id,
                "version_id": a.version_id,
                "action": a.action,
                "actor": a.actor,
                "before_json": a.before_json,
                "after_json": a.after_json,
                "prev_entry_hash": a.prev_entry_hash,
                "entry_hash": a.entry_hash,
                "created_at": a.created_at.isoformat(),
            }
            for a in rows
        ]
    }


@router.get("/audit-logs/verify")
def verify_audit_chain(db: Session = Depends(get_db)):
    from app.platform.audit import verify_audit_hash_chain

    return verify_audit_hash_chain(db)


@router.get("/metrics/summary")
def get_metrics_summary(db: Session = Depends(get_db)):
    total_docs = db.execute(select(func.count(Document.id))).scalar_one() or 0
    docs_by_status = dict(db.execute(select(Document.status, func.count(Document.id)).group_by(Document.status)).all())
    docs_by_lang = dict(
        db.execute(select(Document.detected_language, func.count(Document.id)).group_by(Document.detected_language)).all()
    )
    docs_by_cat = dict(db.execute(select(Document.category, func.count(Document.id)).group_by(Document.category)).all())

    avg_duration_ms = db.execute(
        select(func.avg(ProcessingJob.duration_ms)).where(ProcessingJob.duration_ms.isnot(None))
    ).scalar_one()
    total_jobs = db.execute(select(func.count(ProcessingJob.id))).scalar_one() or 0
    failed_jobs = db.execute(select(func.count(ProcessingJob.id)).where(ProcessingJob.status == "FAILED")).scalar_one() or 0

    open_issues = db.execute(
        select(func.count(ValidationIssue.id)).where(ValidationIssue.is_resolved.is_(False))
    ).scalar_one() or 0
    needs_review_count = db.execute(
        select(func.count(FinancialRecord.id))
        .join(Document, FinancialRecord.document_id == Document.id)
        .where(FinancialRecord.version_id == Document.active_version_id, FinancialRecord.needs_review.is_(True))
    ).scalar_one() or 0
    open_discrepancies = db.execute(
        select(func.count(ReconciliationFinding.id)).where(
            ReconciliationFinding.match_status == "DISCREPANCY",
            ReconciliationFinding.review_status == "OPEN",
        )
    ).scalar_one() or 0

    return {
        "total_documents": total_docs,
        "documents_by_status": docs_by_status,
        "documents_by_language": docs_by_lang,
        "documents_by_category": docs_by_cat,
        "total_jobs": total_jobs,
        "failed_jobs": failed_jobs,
        "avg_processing_duration_ms": round(float(avg_duration_ms), 2) if avg_duration_ms is not None else None,
        "open_validation_issues": open_issues,
        "records_needing_review": needs_review_count,
        "open_reconciliation_discrepancies": open_discrepancies,
    }
