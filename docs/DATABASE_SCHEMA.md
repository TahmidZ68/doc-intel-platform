# Database Schema (15 Tables — PostgreSQL 16 + pgvector)

## Entity Relationship Overview

```mermaid
erDiagram
    documents ||--o{ document_versions : has
    documents ||--o{ processing_jobs : tracks
    document_versions ||--o{ document_pages : contains
    document_versions ||--o{ document_classifications : classifies
    document_versions ||--o{ extraction_results : extracts
    extraction_results ||--o{ extraction_evidence : proves
    document_versions ||--o{ document_chunks : indexes
    document_versions ||--o{ financial_records : projects
    financial_records ||--o{ financial_line_items : items
    financial_records ||--o{ validation_issues : flags
    financial_records ||--o{ manual_corrections : edits
    reconciliation_runs ||--o{ reconciliation_findings : emits
```

## Table Inventory (15 Tables)

### A. Universal Document Intelligence (8 Tables)
1. **`documents`** — File metadata, `sha256_hash`, `active_version_id` (authoritative pointer), `detected_script`, `detected_language`, `language_confidence`, `category`, `status`.
2. **`document_versions`** — Immutable version registry `(document_id, version_number)` with `is_active` synchronized in transaction.
3. **`processing_jobs`** — Async Celery/Redis tracking (`total_units`, `completed_units`, `failed_units`, `duration_ms`, `tokens_prompt`, `tokens_completion`, `estimated_cost_usd`, `error_trace`).
4. **`document_pages`** — Versioned pages/sheets storing both `raw_text` and NFC `normalized_text`, `extraction_route`, `ocr_engine`, `ocr_confidence`, `layout_blocks_json`.
5. **`document_classifications`** — Per-segment category (`INVOICE`, `RECEIPT`, `PURCHASE_ORDER`, `STATEMENT`, `CONTRACT`, `BUSINESS_REPORT`, `FORM`, `OTHER`) + classifier rationale.
6. **`extraction_results`** — Immutable parser/LLM JSON snapshot per segment + `boundary_confidence` + `boundary_status` (`CLEAR` | `AMBIGUOUS_SEGMENT_BOUNDARY`).
7. **`extraction_evidence`** — **Write-once** field-level provenance (`field_path`, `original_text`, `normalized_value`, `missing_reason`, `page_or_sheet_ref`, `row_index`, `bbox_json`, `extraction_method`, `model_or_parser_version`, `verification_status`).
8. **`document_chunks`** — Versioned active-searchable chunks (`raw_content`, `normalized_content`, PostgreSQL `'simple'` `fts_vector` GIN index, `pgvector` HNSW `embedding`).

### B. Specialized Financial Intelligence (5 Tables)
9. **`financial_records`** — Active mutable projection with nullable `Decimal` components (`displayed_subtotal`, `net_subtotal`, `invoice_discount_amount`, `shipping_amount`, `additional_fees`, `credit_or_adjustment`, `tax_amount`, `total`), `tax_mode`, `line_tax_mode`, `component_states_json`, `confidence_heuristic` (provisional), `needs_review`, `review_status`.
10. **`financial_line_items`** — Normalized line items (`description`, `quantity`, `unit_price`, `line_discount_amount`, `tax_amount`, `line_total`).
11. **`validation_issues`** — Rule violations (`MISSING_REQUIRED_FIELD`, `TOTAL_ARITHMETIC_MISMATCH`, `INSUFFICIENT_FINANCIAL_COMPONENTS`, `TAX_MODE_AMBIGUOUS`, `DUPLICATE_INVOICE`, `AMBIGUOUS_SEGMENT_BOUNDARY`, etc.).
12. **`reconciliation_runs`** — Cross-document verification runs recording exact `source_version_ids`, `target_version_ids`, and `algorithm_version`.
13. **`reconciliation_findings`** — Field-level & line-item discrepancy findings with source/target evidence snapshots and `review_status`.

### C. Shared Platform Governance (2 Tables)
14. **`manual_corrections`** — **Append-only** log of header and nested line-item edits (`target_table`, `target_row_id`, `field_path`, `previous_value`, `corrected_value`).
15. **`audit_logs`** — **Append-only** SHA-256 hash-chained audit trail protected alongside `manual_corrections` and `extraction_evidence` by PostgreSQL `BEFORE UPDATE OR DELETE` triggers.
