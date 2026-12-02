from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    AuditLog,
    Document,
    ExtractionEvidence,
    ExtractionResult,
    FinancialRecord,
    ManualCorrection,
    ValidationIssue,
    utcnow,
)
from app.db.session import get_db
from app.platform.audit import append_audit_log
from app.platform.corrections import apply_financial_corrections, derive_field_verification_states
from app.schemas.financial import FinancialCorrectionRequest

router = APIRouter(prefix="/api/v1", tags=["Financial Review & Validation"])


class ReviewActionRequest(BaseModel):
    action: str  # approve | reject
    actor: str = "reviewer"
    note: str | None = None


@router.get("/financial-records")
def list_financial_records(
    needs_review: bool | None = None,
    review_status: str | None = None,
    include_historical: bool = False,
    limit: int = Query(default=50, le=200),
    db: Session = Depends(get_db),
):
    stmt = select(FinancialRecord, Document.filename).join(Document, FinancialRecord.document_id == Document.id)
    if not include_historical:
        stmt = stmt.where(FinancialRecord.version_id == Document.active_version_id)
    if needs_review is not None:
        stmt = stmt.where(FinancialRecord.needs_review == needs_review)
    if review_status:
        stmt = stmt.where(FinancialRecord.review_status == review_status)
    rows = db.execute(stmt.order_by(FinancialRecord.created_at.desc()).limit(limit)).all()
    return {
        "items": [
            {
                "id": r.id,
                "document_id": r.document_id,
                "version_id": r.version_id,
                "filename": fname,
                "source_location": r.source_location,
                "record_subtype": r.record_subtype,
                "invoice_number": r.invoice_number,
                "invoice_date": r.invoice_date.isoformat() if r.invoice_date else None,
                "supplier_name": r.supplier_name,
                "customer_name": r.customer_name,
                "currency": r.currency,
                "total": str(r.total) if r.total is not None else None,
                "tax_mode": r.tax_mode,
                "confidence_heuristic": r.confidence_heuristic,
                "needs_review": r.needs_review,
                "review_status": r.review_status,
            }
            for r, fname in rows
        ]
    }


@router.get("/financial-records/{record_id}")
def get_financial_record_detail(record_id: str, db: Session = Depends(get_db)):
    rec = db.get(FinancialRecord, record_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Financial record not found")

    doc = db.get(Document, rec.document_id)
    ext_res = db.get(ExtractionResult, rec.extraction_result_id)
    ev_rows = db.execute(
        select(ExtractionEvidence).where(ExtractionEvidence.extraction_result_id == rec.extraction_result_id)
    ).scalars().all()
    corr_rows = db.execute(
        select(ManualCorrection).where(ManualCorrection.financial_record_id == rec.id).order_by(ManualCorrection.created_at.asc())
    ).scalars().all()
    audit_rows = db.execute(
        select(AuditLog).where(AuditLog.entity_id == rec.id).order_by(AuditLog.created_at.desc())
    ).scalars().all()

    return {
        "record": {
            "id": rec.id,
            "document_id": rec.document_id,
            "version_id": rec.version_id,
            "filename": doc.filename if doc else None,
            "source_location": rec.source_location,
            "record_subtype": rec.record_subtype,
            "invoice_number": rec.invoice_number,
            "invoice_date": rec.invoice_date.isoformat() if rec.invoice_date else None,
            "supplier_name": rec.supplier_name,
            "customer_name": rec.customer_name,
            "currency": rec.currency,
            "displayed_subtotal": str(rec.displayed_subtotal) if rec.displayed_subtotal is not None else None,
            "net_subtotal": str(rec.net_subtotal) if rec.net_subtotal is not None else None,
            "invoice_discount_amount": str(rec.invoice_discount_amount) if rec.invoice_discount_amount is not None else None,
            "shipping_amount": str(rec.shipping_amount) if rec.shipping_amount is not None else None,
            "additional_fees": str(rec.additional_fees) if rec.additional_fees is not None else None,
            "credit_or_adjustment": str(rec.credit_or_adjustment) if rec.credit_or_adjustment is not None else None,
            "tax_amount": str(rec.tax_amount) if rec.tax_amount is not None else None,
            "tax_mode": rec.tax_mode,
            "line_tax_mode": rec.line_tax_mode,
            "total": str(rec.total) if rec.total is not None else None,
            "is_credit_note": rec.is_credit_note,
            "component_states": rec.component_states_json,
            "confidence_heuristic": rec.confidence_heuristic,
            "confidence_note": "Provisional heuristic v1 (uncalibrated triage score)",
            "needs_review": rec.needs_review,
            "review_status": rec.review_status,
        },
        "line_items": [
            {
                "id": li.id,
                "line_index": li.line_index,
                "description": li.description,
                "quantity": str(li.quantity) if li.quantity is not None else None,
                "unit_price": str(li.unit_price) if li.unit_price is not None else None,
                "line_discount_amount": str(li.line_discount_amount) if li.line_discount_amount is not None else None,
                "tax_amount": str(li.tax_amount) if li.tax_amount is not None else None,
                "line_total": str(li.line_total) if li.line_total is not None else None,
            }
            for li in rec.line_items
        ],
        "validation_issues": [
            {
                "id": iss.id,
                "rule_code": iss.rule_code,
                "severity": iss.severity,
                "field_name": iss.field_name,
                "message": iss.message,
                "details_json": iss.details_json,
                "is_resolved": iss.is_resolved,
            }
            for iss in rec.validation_issues
        ],
        "derived_evidence": derive_field_verification_states(ev_rows, corr_rows, rec.review_status),
        "raw_extraction_snapshot": ext_res.raw_json if ext_res else None,
        "manual_corrections": [
            {
                "id": c.id,
                "target_table": c.target_table,
                "target_row_id": c.target_row_id,
                "field_path": c.field_path,
                "previous_value": c.previous_value,
                "corrected_value": c.corrected_value,
                "reason": c.reason,
                "corrected_by": c.corrected_by,
                "created_at": c.created_at.isoformat(),
            }
            for c in corr_rows
        ],
        "audit_history": [
            {
                "id": a.id,
                "action": a.action,
                "actor": a.actor,
                "before_json": a.before_json,
                "after_json": a.after_json,
                "entry_hash": a.entry_hash,
                "created_at": a.created_at.isoformat(),
            }
            for a in audit_rows
        ],
    }


@router.patch("/financial-records/{record_id}/correct")
def correct_financial_record(
    record_id: str,
    payload: FinancialCorrectionRequest,
    db: Session = Depends(get_db),
):
    rec = db.get(FinancialRecord, record_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Financial record not found")
    updated = apply_financial_corrections(db, rec, payload)
    return {
        "id": updated.id,
        "review_status": updated.review_status,
        "needs_review": updated.needs_review,
        "validation_issue_count": len(updated.validation_issues),
    }


@router.post("/financial-records/{record_id}/review")
def review_financial_record(
    record_id: str,
    payload: ReviewActionRequest,
    db: Session = Depends(get_db),
):
    rec = db.get(FinancialRecord, record_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Financial record not found")

    action = payload.action.lower()
    if action not in {"approve", "reject"}:
        raise HTTPException(status_code=400, detail="action must be 'approve' or 'reject'")

    prev_status = rec.review_status
    rec.review_status = "APPROVED" if action == "approve" else "REJECTED"
    if action == "approve":
        rec.needs_review = False
        for iss in rec.validation_issues:
            iss.is_resolved = True
    rec.updated_at = utcnow()

    append_audit_log(
        db,
        entity_type="financial_record",
        entity_id=rec.id,
        version_id=rec.version_id,
        action=f"HUMAN_{rec.review_status}",
        actor=payload.actor,
        before_json={"review_status": prev_status},
        after_json={"review_status": rec.review_status, "note": payload.note},
    )
    db.commit()
    return {"id": rec.id, "review_status": rec.review_status, "needs_review": rec.needs_review}


@router.get("/validation-issues")
def list_validation_issues(
    severity: str | None = None,
    unresolved_only: bool = True,
    limit: int = 100,
    db: Session = Depends(get_db),
):
    stmt = (
        select(ValidationIssue, FinancialRecord.invoice_number, Document.filename)
        .join(FinancialRecord, ValidationIssue.financial_record_id == FinancialRecord.id)
        .join(Document, FinancialRecord.document_id == Document.id)
        .where(FinancialRecord.version_id == Document.active_version_id)
    )
    if severity:
        stmt = stmt.where(ValidationIssue.severity == severity)
    if unresolved_only:
        stmt = stmt.where(ValidationIssue.is_resolved.is_(False))
    rows = db.execute(stmt.order_by(ValidationIssue.created_at.desc()).limit(limit)).all()
    return {
        "items": [
            {
                "id": iss.id,
                "financial_record_id": iss.financial_record_id,
                "invoice_number": inv_no,
                "filename": fname,
                "rule_code": iss.rule_code,
                "severity": iss.severity,
                "field_name": iss.field_name,
                "message": iss.message,
                "is_resolved": iss.is_resolved,
                "created_at": iss.created_at.isoformat(),
            }
            for iss, inv_no, fname in rows
        ]
    }
