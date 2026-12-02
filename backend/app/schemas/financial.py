from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from pydantic import BaseModel, Field

from app.schemas.common import ComponentPresence, IssueSeverity, LineTaxMode, MissingReason, TaxMode


class ExtractedLineItemLLM(BaseModel):
    description: str | None = None
    quantity: str | float | None = None
    unit_price: str | float | None = None
    line_discount_amount: str | float | None = None
    tax_amount: str | float | None = None
    line_total: str | float | None = None
    original_text: str | None = None


class ExtractedInvoiceLLM(BaseModel):
    record_subtype: str = "INVOICE"  # INVOICE | RECEIPT | PURCHASE_ORDER | STATEMENT
    invoice_number: str | None = None
    invoice_date: str | None = None
    supplier_name: str | None = None
    customer_name: str | None = None
    currency: str | None = None
    displayed_subtotal: str | float | None = None
    net_subtotal: str | float | None = None
    invoice_discount_amount: str | float | None = None
    shipping_amount: str | float | None = None
    additional_fees: str | float | None = None
    credit_or_adjustment: str | float | None = None
    tax_amount: str | float | None = None
    tax_mode: TaxMode = TaxMode.UNKNOWN
    line_tax_mode: LineTaxMode = LineTaxMode.UNKNOWN
    total: str | float | None = None
    is_credit_note: bool = False
    line_items: list[ExtractedLineItemLLM] = Field(default_factory=list)
    component_presence: dict[str, ComponentPresence] = Field(default_factory=dict)
    uncertain_fields: list[str] = Field(default_factory=list)
    missing_reasons: dict[str, MissingReason] = Field(default_factory=dict)
    evidence_quotes: dict[str, str] = Field(default_factory=dict)
    field_page_refs: dict[str, str] = Field(default_factory=dict)


class NormalizedLineItem(BaseModel):
    line_index: int
    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    line_discount_amount: Decimal | None = None
    tax_amount: Decimal | None = None
    line_total: Decimal | None = None


class NormalizedFinancialRecord(BaseModel):
    record_subtype: str = "INVOICE"
    source_location: str
    invoice_number: str | None = None
    normalized_invoice_number: str | None = None
    invoice_date: date | None = None
    supplier_name: str | None = None
    normalized_supplier: str | None = None
    customer_name: str | None = None
    currency: str | None = None
    displayed_subtotal: Decimal | None = None
    net_subtotal: Decimal | None = None
    invoice_discount_amount: Decimal | None = None
    shipping_amount: Decimal | None = None
    additional_fees: Decimal | None = None
    credit_or_adjustment: Decimal | None = None
    tax_amount: Decimal | None = None
    tax_mode: TaxMode = TaxMode.UNKNOWN
    line_tax_mode: LineTaxMode = LineTaxMode.UNKNOWN
    total: Decimal | None = None
    is_credit_note: bool = False
    component_states: dict[str, ComponentPresence] = Field(default_factory=dict)
    line_items: list[NormalizedLineItem] = Field(default_factory=list)


class ValidationIssueOut(BaseModel):
    rule_code: str
    severity: IssueSeverity
    field_name: str | None = None
    message: str
    details_json: dict[str, Any] | None = None


class LineItemPatch(BaseModel):
    action: str  # UPDATE_LINE | ADD_LINE | DELETE_LINE
    line_item_id: str | None = None
    line_index: int | None = None
    description: str | None = None
    quantity: str | float | None = None
    unit_price: str | float | None = None
    line_discount_amount: str | float | None = None
    tax_amount: str | float | None = None
    line_total: str | float | None = None


class FinancialCorrectionRequest(BaseModel):
    header_updates: dict[str, Any] = Field(default_factory=dict)
    line_item_patches: list[LineItemPatch] = Field(default_factory=list)
    reason: str | None = None
    corrected_by: str = "reviewer"


class ReconcileRequest(BaseModel):
    mode: str = "PDF_TO_PDF"  # PDF_TO_PDF | PDF_TO_EXCEL | MULTI_DOC
    source_document_ids: list[str]
    target_document_ids: list[str]
