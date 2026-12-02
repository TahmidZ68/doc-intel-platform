from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Computed,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    event,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONType, TSVectorType, VectorType


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


# =====================================================================
# A. UNIVERSAL DOCUMENT INTELLIGENCE (8 TABLES)
# =====================================================================


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    file_ext: Mapped[str] = mapped_column(String(16), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    storage_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    active_version_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("document_versions.id", use_alter=True, name="fk_documents_active_version_id"),
        nullable=True,
    )
    page_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    detected_script: Mapped[str] = mapped_column(String(32), default="UNKNOWN", nullable=False)
    detected_language: Mapped[str] = mapped_column(String(32), default="unknown", nullable=False)
    language_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    category: Mapped[str] = mapped_column(String(64), default="UNKNOWN", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False, index=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    versions: Mapped[list[DocumentVersion]] = relationship(
        back_populates="document",
        foreign_keys="DocumentVersion.document_id",
        cascade="all, delete-orphan",
    )


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    __table_args__ = (UniqueConstraint("document_id", "version_number", name="uq_doc_version_num"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    trigger_reason: Mapped[str] = mapped_column(String(32), default="INITIAL", nullable=False)
    pipeline_version: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    document: Mapped[Document] = relationship(back_populates="versions", foreign_keys=[document_id])


class ProcessingJob(Base):
    __tablename__ = "processing_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    celery_task_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    job_type: Mapped[str] = mapped_column(String(32), default="INGEST", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="QUEUED", nullable=False, index=True)
    total_units: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_units: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_units: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_prompt: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tokens_completion: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    estimated_cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"), nullable=False)
    error_trace: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class DocumentPage(Base):
    __tablename__ = "document_pages"
    __table_args__ = (UniqueConstraint("version_id", "page_index", name="uq_version_page_index"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    page_or_sheet_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    page_index: Mapped[int] = mapped_column(Integer, nullable=False)
    extraction_route: Mapped[str] = mapped_column(String(32), nullable=False)
    ocr_engine: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ocr_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    detected_script: Mapped[str] = mapped_column(String(32), default="UNKNOWN", nullable=False)
    detected_language: Mapped[str] = mapped_column(String(32), default="unknown", nullable=False)
    language_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    raw_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    normalized_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    layout_blocks_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="COMPLETED", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class DocumentClassification(Base):
    __tablename__ = "document_classifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    segment_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    confidence_heuristic: Mapped[float] = mapped_column(Float, nullable=False)
    classifier_source: Mapped[str] = mapped_column(String(32), nullable=False)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ExtractionResult(Base):
    __tablename__ = "extraction_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    segment_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    boundary_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    boundary_status: Mapped[str] = mapped_column(String(32), default="CLEAR", nullable=False)
    schema_type: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    model_or_parser_version: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    confidence_heuristic: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ExtractionEvidence(Base):
    """Write-once immutable evidence per extracted field."""

    __tablename__ = "extraction_evidence"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    extraction_result_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("extraction_results.id", ondelete="CASCADE"), nullable=False, index=True
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    field_path: Mapped[str] = mapped_column(String(128), nullable=False)
    original_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    normalized_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    missing_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    page_or_sheet_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    row_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bbox_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    extraction_method: Mapped[str] = mapped_column(String(64), nullable=False)
    model_or_parser_version: Mapped[str] = mapped_column(String(128), nullable=False)
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    page_or_sheet_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    detected_language: Mapped[str] = mapped_column(String(32), default="unknown", nullable=False)
    raw_content: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_content: Mapped[str] = mapped_column(Text, nullable=False)
    fts_vector: Mapped[str | None] = mapped_column(TSVectorType, nullable=True)
    embedding: Mapped[list[float] | None] = mapped_column(VectorType(1536), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


# =====================================================================
# B. SPECIALIZED FINANCIAL INTELLIGENCE (5 TABLES)
# =====================================================================


class FinancialRecord(Base):
    """Active mutable projection for a specific document version."""

    __tablename__ = "financial_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    extraction_result_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("extraction_results.id", ondelete="CASCADE"), nullable=False
    )
    source_location: Mapped[str] = mapped_column(String(128), nullable=False)
    record_subtype: Mapped[str] = mapped_column(String(32), default="INVOICE", nullable=False)
    invoice_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    normalized_invoice_number: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    supplier_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    normalized_supplier: Mapped[str | None] = mapped_column(String(512), nullable=True, index=True)
    customer_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(16), nullable=True)

    displayed_subtotal: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    net_subtotal: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    invoice_discount_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    shipping_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    additional_fees: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    credit_or_adjustment: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    tax_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    tax_mode: Mapped[str] = mapped_column(String(32), default="UNKNOWN", nullable=False)
    line_tax_mode: Mapped[str] = mapped_column(String(32), default="UNKNOWN", nullable=False)
    total: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    is_credit_note: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    component_states_json: Mapped[dict[str, str]] = mapped_column(JSONType, default=dict, nullable=False)

    confidence_heuristic: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    review_status: Mapped[str] = mapped_column(String(32), default="UNREVIEWED", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    line_items: Mapped[list[FinancialLineItem]] = relationship(
        back_populates="financial_record", cascade="all, delete-orphan", order_by="FinancialLineItem.line_index"
    )
    validation_issues: Mapped[list[ValidationIssue]] = relationship(
        back_populates="financial_record", cascade="all, delete-orphan"
    )


class FinancialLineItem(Base):
    __tablename__ = "financial_line_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    financial_record_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("financial_records.id", ondelete="CASCADE"), nullable=False, index=True
    )
    line_index: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    line_discount_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    tax_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    line_total: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)

    financial_record: Mapped[FinancialRecord] = relationship(back_populates="line_items")


class ValidationIssue(Base):
    __tablename__ = "validation_issues"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    financial_record_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("financial_records.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False)
    field_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    is_resolved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    financial_record: Mapped[FinancialRecord] = relationship(back_populates="validation_issues")


class ReconciliationRun(Base):
    __tablename__ = "reconciliation_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False)
    source_document_ids: Mapped[list[str]] = mapped_column(JSONType, nullable=False)
    target_document_ids: Mapped[list[str]] = mapped_column(JSONType, nullable=False)
    source_version_ids: Mapped[list[str]] = mapped_column(JSONType, nullable=False)
    target_version_ids: Mapped[list[str]] = mapped_column(JSONType, nullable=False)
    summary_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    findings: Mapped[list[ReconciliationFinding]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class ReconciliationFinding(Base):
    __tablename__ = "reconciliation_findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("reconciliation_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_record_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("financial_records.id", ondelete="SET NULL"), nullable=True
    )
    target_record_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("financial_records.id", ondelete="SET NULL"), nullable=True
    )
    source_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    target_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False)
    match_status: Mapped[str] = mapped_column(String(32), nullable=False)
    match_method: Mapped[str] = mapped_column(String(32), nullable=False)
    match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    matched_invoice_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    field_diffs_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    evidence_json: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    review_status: Mapped[str] = mapped_column(String(32), default="OPEN", nullable=False)

    run: Mapped[ReconciliationRun] = relationship(back_populates="findings")


# =====================================================================
# C. SHARED PLATFORM GOVERNANCE — APPEND-ONLY (2 TABLES)
# =====================================================================


class ManualCorrection(Base):
    """Insert-only log of human field/line-item corrections."""

    __tablename__ = "manual_corrections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    financial_record_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("financial_records.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_table: Mapped[str] = mapped_column(String(64), nullable=False)
    target_row_id: Mapped[str] = mapped_column(String(36), nullable=False)
    field_path: Mapped[str] = mapped_column(String(128), nullable=False)
    evidence_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("extraction_evidence.id", ondelete="SET NULL"), nullable=True
    )
    previous_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    corrected_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    corrected_by: Mapped[str] = mapped_column(String(128), default="reviewer", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AuditLog(Base):
    """Append-only tamper-evident audit trail."""

    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    actor: Mapped[str] = mapped_column(String(128), default="system", nullable=False)
    before_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    after_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    prev_entry_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entry_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


# PostgreSQL-level append-only triggers & indexes
Index("ix_document_chunks_fts", DocumentChunk.fts_vector, postgresql_using="gin")
Index("ix_document_chunks_embedding", DocumentChunk.embedding, postgresql_using="hnsw", postgresql_ops={"embedding": "vector_cosine_ops"})

POSTGRES_APPEND_ONLY_SQL = """
CREATE OR REPLACE FUNCTION prevent_append_only_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'Table % is append-only; % operations are prohibited', TG_TABLE_NAME, TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_audit_logs_immutable ON audit_logs;
CREATE TRIGGER trg_audit_logs_immutable
BEFORE UPDATE OR DELETE ON audit_logs
FOR EACH ROW EXECUTE FUNCTION prevent_append_only_mutation();

DROP TRIGGER IF EXISTS trg_manual_corrections_immutable ON manual_corrections;
CREATE TRIGGER trg_manual_corrections_immutable
BEFORE UPDATE OR DELETE ON manual_corrections
FOR EACH ROW EXECUTE FUNCTION prevent_append_only_mutation();

DROP TRIGGER IF EXISTS trg_extraction_evidence_immutable ON extraction_evidence;
CREATE TRIGGER trg_extraction_evidence_immutable
BEFORE UPDATE OR DELETE ON extraction_evidence
FOR EACH ROW EXECUTE FUNCTION prevent_append_only_mutation();

CREATE OR REPLACE FUNCTION sync_chunk_fts_vector()
RETURNS TRIGGER AS $$
BEGIN
    NEW.fts_vector := to_tsvector('simple', coalesce(NEW.normalized_content, ''));
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_document_chunks_fts ON document_chunks;
CREATE TRIGGER trg_document_chunks_fts
BEFORE INSERT OR UPDATE OF normalized_content ON document_chunks
FOR EACH ROW EXECUTE FUNCTION sync_chunk_fts_vector();
"""


@event.listens_for(Base.metadata, "after_create")
def _install_pg_triggers(target, connection, **kw):
    if connection.dialect.name == "postgresql":
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        connection.execute(text(POSTGRES_APPEND_ONLY_SQL))
