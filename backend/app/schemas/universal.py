from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field

from app.schemas.common import DocumentCategory, EvidenceItem, MissingReason, ScriptType


class LanguageDetectionResult(BaseModel):
    detected_script: ScriptType
    primary_script: ScriptType = ScriptType.UNKNOWN
    secondary_scripts: list[str] = Field(default_factory=list)
    detected_language: str
    language_confidence: float | None = None
    script_ratios: dict[str, float] = Field(default_factory=dict)


class PageContent(BaseModel):
    page_index: int
    page_or_sheet_ref: str
    extraction_route: str
    ocr_engine: str | None = None
    ocr_confidence: float | None = None
    detected_script: ScriptType = ScriptType.UNKNOWN
    detected_language: str = "unknown"
    language_confidence: float | None = None
    raw_text: str = ""
    normalized_text: str = ""
    layout_blocks: list[dict[str, Any]] = Field(default_factory=list)
    status: str = "COMPLETED"
    error_message: str | None = None


class DocumentSegment(BaseModel):
    segment_ref: str
    page_indices: list[int]
    page_refs: list[str]
    boundary_confidence: float = 1.0
    boundary_status: str = "CLEAR"  # CLEAR | AMBIGUOUS_SEGMENT_BOUNDARY
    boundary_signals: list[str] = Field(default_factory=list)
    raw_text: str
    normalized_text: str


class ClassificationOutput(BaseModel):
    category: DocumentCategory
    confidence_heuristic: float = Field(ge=0.0, le=1.0)
    classifier_source: str
    rationale: str


class ExtractedFieldSpec(BaseModel):
    value: Any = None
    original_text: str | None = None
    page_or_sheet_ref: str | None = None
    row_index: int | None = None
    missing_reason: MissingReason | None = None


class GenericDocumentExtraction(BaseModel):
    document_type: DocumentCategory = DocumentCategory.OTHER
    title: str | None = None
    document_number: str | None = None
    document_date: str | None = None
    parties: list[str] = Field(default_factory=list)
    monetary_mentions: list[str] = Field(default_factory=list)
    summary: str | None = None
    key_fields_kv: dict[str, Any] = Field(default_factory=dict)
    uncertain_fields: list[str] = Field(default_factory=list)
    evidence_quotes: dict[str, str] = Field(default_factory=dict)


class UniversalExtractionEnvelope(BaseModel):
    schema_type: str
    payload: dict[str, Any]
    evidence: list[EvidenceItem]
    model_or_parser_version: str
    prompt_version: str
    confidence_heuristic: float
