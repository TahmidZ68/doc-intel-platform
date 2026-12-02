from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import (
    Document,
    DocumentClassification,
    DocumentPage,
    DocumentVersion,
    ExtractionEvidence,
    ExtractionResult,
    FinancialRecord,
    ProcessingJob,
)
from app.db.session import get_db
from app.platform.audit import append_audit_log
from app.universal.ingestion import IngestionValidationError, validate_and_store_upload
from app.workers.tasks import process_document_task

router = APIRouter(prefix="/api/v1/documents", tags=["Documents"])


def _enqueue_or_run(db: Session, doc_id: str, ver_id: str, job_id: str) -> str | None:
    cfg = get_settings()
    if cfg.run_tasks_eager:
        from app.workers.pipeline import process_document_version

        try:
            process_document_version(db, document_id=doc_id, version_id=ver_id, job_id=job_id, settings=cfg)
        except Exception:
            pass  # Failure state and error_trace already persisted to DB
        return "eager-inline"
    try:
        async_res = process_document_task.delay(doc_id, ver_id, job_id)
        return async_res.id
    except Exception:
        # Fallback if Redis/Celery broker is unreachable during standalone local runs
        from app.workers.pipeline import process_document_version

        try:
            process_document_version(db, document_id=doc_id, version_id=ver_id, job_id=job_id, settings=cfg)
        except Exception:
            pass
        return "inline-fallback"


@router.post("/upload", status_code=status.HTTP_202_ACCEPTED)
async def upload_documents(
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
):
    cfg = get_settings()
    results = []
    for f in files:
        content = await f.read()
        try:
            validated = validate_and_store_upload(f.filename or "document", content, settings=cfg)
        except IngestionValidationError as exc:
            results.append(
                {
                    "filename": f.filename,
                    "accepted": False,
                    "error_code": exc.code,
                    "error_message": exc.message,
                }
            )
            continue

        existing_dup = db.execute(
            select(Document).where(Document.sha256_hash == validated.sha256_hash).limit(1)
        ).scalar_one_or_none()

        doc = Document(
            filename=validated.original_filename,
            file_ext=validated.file_ext,
            mime_type=validated.mime_type,
            file_size_bytes=validated.file_size_bytes,
            sha256_hash=validated.sha256_hash,
            storage_path=str(validated.storage_path),
            status="PENDING",
        )
        db.add(doc)
        db.flush()

        ver = DocumentVersion(
            document_id=doc.id,
            version_number=1,
            is_active=True,
            trigger_reason="INITIAL",
            pipeline_version=cfg.pipeline_version,
        )
        db.add(ver)
        db.flush()
        doc.active_version_id = ver.id

        job = ProcessingJob(
            document_id=doc.id,
            version_id=ver.id,
            job_type="INGEST",
            status="QUEUED",
        )
        db.add(job)
        append_audit_log(
            db,
            entity_type="document",
            entity_id=doc.id,
            version_id=ver.id,
            action="INGESTED",
            actor="api",
            after_json={"filename": doc.filename, "sha256": doc.sha256_hash, "duplicate_of": existing_dup.id if existing_dup else None},
        )
        db.commit()

        task_id = _enqueue_or_run(db, doc.id, ver.id, job.id)
        job_refreshed = db.get(ProcessingJob, job.id)
        if job_refreshed and task_id:
            job_refreshed.celery_task_id = task_id
            db.commit()

        results.append(
            {
                "accepted": True,
                "document_id": doc.id,
                "version_id": ver.id,
                "job_id": job.id,
                "filename": doc.filename,
                "duplicate_file_of": existing_dup.id if existing_dup else None,
                "status": db.get(Document, doc.id).status,
            }
        )

    return {"uploaded": results}


@router.get("")
def list_documents(
    status_filter: str | None = Query(default=None, alias="status"),
    category: str | None = None,
    language: str | None = None,
    limit: int = Query(default=50, le=200),
    offset: int = 0,
    db: Session = Depends(get_db),
):
    stmt = select(Document).order_by(Document.created_at.desc())
    if status_filter:
        stmt = stmt.where(Document.status == status_filter)
    if category:
        stmt = stmt.where(Document.category == category)
    if language:
        stmt = stmt.where(Document.detected_language == language)
    docs = db.execute(stmt.offset(offset).limit(limit)).scalars().all()

    out = []
    for d in docs:
        fin_recs = db.execute(
            select(FinancialRecord).where(
                FinancialRecord.document_id == d.id,
                FinancialRecord.version_id == d.active_version_id,
            )
        ).scalars().all()
        out.append(
            {
                "id": d.id,
                "filename": d.filename,
                "file_ext": d.file_ext,
                "file_size_bytes": d.file_size_bytes,
                "sha256_hash": d.sha256_hash,
                "active_version_id": d.active_version_id,
                "page_count": d.page_count,
                "detected_script": d.detected_script,
                "detected_language": d.detected_language,
                "language_confidence": d.language_confidence,
                "category": d.category,
                "status": d.status,
                "financial_record_count": len(fin_recs),
                "needs_review_count": sum(1 for r in fin_recs if r.needs_review),
                "created_at": d.created_at.isoformat(),
            }
        )
    return {"items": out, "count": len(out)}


@router.get("/{document_id}")
def get_document_detail(
    document_id: str,
    version_id: str | None = None,
    db: Session = Depends(get_db),
):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    target_ver_id = version_id or doc.active_version_id
    versions = db.execute(
        select(DocumentVersion).where(DocumentVersion.document_id == doc.id).order_by(DocumentVersion.version_number.desc())
    ).scalars().all()
    pages = db.execute(
        select(DocumentPage).where(DocumentPage.version_id == target_ver_id).order_by(DocumentPage.page_index.asc())
    ).scalars().all()
    classifications = db.execute(
        select(DocumentClassification).where(DocumentClassification.version_id == target_ver_id)
    ).scalars().all()
    extractions = db.execute(
        select(ExtractionResult).where(ExtractionResult.version_id == target_ver_id)
    ).scalars().all()
    fin_records = db.execute(
        select(FinancialRecord).where(FinancialRecord.version_id == target_ver_id)
    ).scalars().all()
    evidence = db.execute(
        select(ExtractionEvidence).where(ExtractionEvidence.version_id == target_ver_id)
    ).scalars().all()

    return {
        "document": {
            "id": doc.id,
            "filename": doc.filename,
            "file_ext": doc.file_ext,
            "mime_type": doc.mime_type,
            "file_size_bytes": doc.file_size_bytes,
            "sha256_hash": doc.sha256_hash,
            "active_version_id": doc.active_version_id,
            "viewing_version_id": target_ver_id,
            "page_count": doc.page_count,
            "detected_script": doc.detected_script,
            "detected_language": doc.detected_language,
            "language_confidence": doc.language_confidence,
            "category": doc.category,
            "status": doc.status,
            "error_code": doc.error_code,
            "error_message": doc.error_message,
            "created_at": doc.created_at.isoformat(),
        },
        "versions": [
            {
                "id": v.id,
                "version_number": v.version_number,
                "is_active": v.is_active,
                "trigger_reason": v.trigger_reason,
                "pipeline_version": v.pipeline_version,
                "created_at": v.created_at.isoformat(),
            }
            for v in versions
        ],
        "pages": [
            {
                "id": p.id,
                "page_index": p.page_index,
                "page_or_sheet_ref": p.page_or_sheet_ref,
                "extraction_route": p.extraction_route,
                "ocr_engine": p.ocr_engine,
                "ocr_confidence": p.ocr_confidence,
                "detected_script": p.detected_script,
                "detected_language": p.detected_language,
                "language_confidence": p.language_confidence,
                "raw_text": p.raw_text,
                "normalized_text": p.normalized_text,
                "status": p.status,
                "error_message": p.error_message,
            }
            for p in pages
        ],
        "classifications": [
            {
                "segment_ref": c.segment_ref,
                "category": c.category,
                "confidence_heuristic": c.confidence_heuristic,
                "classifier_source": c.classifier_source,
                "rationale": c.rationale,
            }
            for c in classifications
        ],
        "extraction_results": [
            {
                "id": e.id,
                "segment_ref": e.segment_ref,
                "boundary_confidence": e.boundary_confidence,
                "boundary_status": e.boundary_status,
                "schema_type": e.schema_type,
                "raw_json": e.raw_json,
                "model_or_parser_version": e.model_or_parser_version,
                "confidence_heuristic": e.confidence_heuristic,
            }
            for e in extractions
        ],
        "financial_records": [
            {
                "id": f.id,
                "source_location": f.source_location,
                "invoice_number": f.invoice_number,
                "supplier_name": f.supplier_name,
                "total": str(f.total) if f.total is not None else None,
                "currency": f.currency,
                "confidence_heuristic": f.confidence_heuristic,
                "needs_review": f.needs_review,
                "review_status": f.review_status,
            }
            for f in fin_records
        ],
        "evidence_count": len(evidence),
    }
