from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.routes.documents import _enqueue_or_run
from app.config import get_settings
from app.db.models import Document, DocumentVersion, ProcessingJob
from app.db.session import get_db
from app.platform.audit import append_audit_log

router = APIRouter(prefix="/api/v1/jobs", tags=["Jobs"])


@router.get("")
def list_jobs(limit: int = 50, db: Session = Depends(get_db)):
    jobs = db.execute(select(ProcessingJob).order_by(ProcessingJob.created_at.desc()).limit(limit)).scalars().all()
    return {
        "items": [
            {
                "id": j.id,
                "document_id": j.document_id,
                "version_id": j.version_id,
                "job_type": j.job_type,
                "status": j.status,
                "total_units": j.total_units,
                "completed_units": j.completed_units,
                "failed_units": j.failed_units,
                "attempt_count": j.attempt_count,
                "duration_ms": j.duration_ms,
                "tokens_prompt": j.tokens_prompt,
                "tokens_completion": j.tokens_completion,
                "estimated_cost_usd": str(j.estimated_cost_usd),
                "error_trace": j.error_trace,
                "created_at": j.created_at.isoformat(),
                "completed_at": j.completed_at.isoformat() if j.completed_at else None,
            }
            for j in jobs
        ]
    }


@router.get("/{job_id}")
def get_job_status(job_id: str, db: Session = Depends(get_db)):
    j = db.get(ProcessingJob, job_id)
    if not j:
        raise HTTPException(status_code=404, detail="Job not found")
    progress_pct = round((j.completed_units / j.total_units) * 100.0, 2) if j.total_units > 0 else 0.0
    return {
        "id": j.id,
        "document_id": j.document_id,
        "version_id": j.version_id,
        "celery_task_id": j.celery_task_id,
        "job_type": j.job_type,
        "status": j.status,
        "progress_pct": progress_pct,
        "total_units": j.total_units,
        "completed_units": j.completed_units,
        "failed_units": j.failed_units,
        "attempt_count": j.attempt_count,
        "duration_ms": j.duration_ms,
        "tokens_prompt": j.tokens_prompt,
        "tokens_completion": j.tokens_completion,
        "estimated_cost_usd": str(j.estimated_cost_usd),
        "error_trace": j.error_trace,
    }


@router.post("/{job_id}/reprocess", status_code=status.HTTP_202_ACCEPTED)
def reprocess_job(job_id: str, db: Session = Depends(get_db)):
    """Create a new document version (N+1) without overwriting prior version data."""
    old_job = db.get(ProcessingJob, job_id)
    if not old_job:
        raise HTTPException(status_code=404, detail="Job not found")
    doc = db.get(Document, old_job.document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    max_ver = db.execute(
        select(func.max(DocumentVersion.version_number)).where(DocumentVersion.document_id == doc.id)
    ).scalar_one() or 0

    cfg = get_settings()
    new_ver = DocumentVersion(
        document_id=doc.id,
        version_number=max_ver + 1,
        is_active=False,  # Flips atomically upon completion (authoritative active_version_id preserved until ready)
        trigger_reason="REPROCESS",
        pipeline_version=cfg.pipeline_version,
    )
    db.add(new_ver)
    db.flush()

    new_job = ProcessingJob(
        document_id=doc.id,
        version_id=new_ver.id,
        job_type="REPROCESS",
        status="QUEUED",
    )
    db.add(new_job)
    append_audit_log(
        db,
        entity_type="document",
        entity_id=doc.id,
        version_id=new_ver.id,
        action="REPROCESS_TRIGGERED",
        actor="api",
        after_json={"previous_job_id": old_job.id, "new_version_number": new_ver.version_number},
    )
    db.commit()

    task_id = _enqueue_or_run(db, doc.id, new_ver.id, new_job.id)
    refreshed = db.get(ProcessingJob, new_job.id)
    if refreshed and task_id:
        refreshed.celery_task_id = task_id
        db.commit()

    return {
        "document_id": doc.id,
        "new_version_id": new_ver.id,
        "new_version_number": new_ver.version_number,
        "new_job_id": new_job.id,
        "status": db.get(ProcessingJob, new_job.id).status,
    }
