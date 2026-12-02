from __future__ import annotations

from app.db.session import SessionLocal
from app.workers.celery_app import celery_app
from app.workers.pipeline import process_document_version


@celery_app.task(bind=True, name="process_document_task", max_retries=3, default_retry_delay=10)
def process_document_task(self, document_id: str, version_id: str, job_id: str) -> dict[str, str]:
    db = SessionLocal()
    can_retry = self.request.retries < self.max_retries
    try:
        process_document_version(
            db, document_id=document_id, version_id=version_id, job_id=job_id, can_retry=can_retry
        )
        return {"document_id": document_id, "version_id": version_id, "status": "COMPLETED"}
    except Exception as exc:
        if can_retry and "CORRUPT" not in str(exc).upper():
            raise self.retry(exc=exc, countdown=2 ** (self.request.retries + 1))
        return {"document_id": document_id, "version_id": version_id, "status": "FAILED"}
    finally:
        db.close()
