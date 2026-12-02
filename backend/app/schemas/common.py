from __future__ import annotations

from enum import StrEnum
from typing import Any
from pydantic import BaseModel, Field


class DocumentStatus(StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"


class JobStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"


class ExtractionMethod(StrEnum):
    DIGITAL_PDF = "DIGITAL_PDF"
    OCR_RAPIDOCR = "OCR_RAPIDOCR"
    OCR_TESSERACT = "OCR_TESSERACT"
    SPREADSHEET_DETERMINISTIC = "SPREADSHEET_DETERMINISTIC"
    LLM_STRUCTURED = "LLM_STRUCTURED"


class VerificationStatus(StrEnum):
    GROUNDED_EXACT = "GROUNDED_EXACT"
    GROUNDED_FUZZY = "GROUNDED_FUZZY"
    UNGROUNDED = "UNGROUNDED"
    MISSING = "MISSING"
    HUMAN_VERIFIED = "HUMAN_VERIFIED"
    HUMAN_CORRECTED = "HUMAN_CORRECTED"


class MissingReason(StrEnum):
    NOT_PRESENT_IN_SOURCE = "NOT_PRESENT_IN_SOURCE"
    ILLEGIBLE_OCR = "ILLEGIBLE_OCR"
    UNCERTAIN_AMBIGUOUS = "UNCERTAIN_AMBIGUOUS"
    NOT_APPLICABLE_FOR_DOC_TYPE = "NOT_APPLICABLE_FOR_DOC_TYPE"


class ScriptType(StrEnum):
    LATIN = "LATIN"
    BENGALI = "BENGALI"
    ARABIC = "ARABIC"
    CJK = "CJK"
    MIXED = "MIXED"
    UNKNOWN = "UNKNOWN"


class DocumentCategory(StrEnum):
    INVOICE = "INVOICE"
    RECEIPT = "RECEIPT"
    PURCHASE_ORDER = "PURCHASE_ORDER"
    STATEMENT = "STATEMENT"
    CONTRACT = "CONTRACT"
    BUSINESS_REPORT = "BUSINESS_REPORT"
    FORM = "FORM"
    OTHER = "OTHER"
    UNKNOWN = "UNKNOWN"


class ComponentPresence(StrEnum):
    ZERO_CONFIRMED = "ZERO_CONFIRMED"
    VALUE_EXTRACTED = "VALUE_EXTRACTED"
    NOT_PRESENT = "NOT_PRESENT"
    UNCERTAIN = "UNCERTAIN"


class TaxMode(StrEnum):
    EXCLUSIVE = "EXCLUSIVE"
    INCLUSIVE = "INCLUSIVE"
    MIXED = "MIXED"
    UNKNOWN = "UNKNOWN"


class LineTaxMode(StrEnum):
    TAX_EXCLUSIVE = "TAX_EXCLUSIVE"
    TAX_INCLUSIVE = "TAX_INCLUSIVE"
    UNKNOWN = "UNKNOWN"


class IssueSeverity(StrEnum):
    ERROR = "ERROR"
    WARNING = "WARNING"
    ANOMALY_INDICATOR = "ANOMALY_INDICATOR"
    INFO = "INFO"


class BoundingBox(BaseModel):
    x0: float = Field(ge=0.0, le=1.0)
    y0: float = Field(ge=0.0, le=1.0)
    x1: float = Field(ge=0.0, le=1.0)
    y1: float = Field(ge=0.0, le=1.0)


class EvidenceItem(BaseModel):
    field_path: str
    original_text: str | None = None
    normalized_value: str | None = None
    missing_reason: MissingReason | None = None
    page_or_sheet_ref: str
    row_index: int | None = None
    bbox_json: dict[str, Any] | None = None
    extraction_method: ExtractionMethod
    model_or_parser_version: str
    verification_status: VerificationStatus
