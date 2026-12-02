# Multilingual AI Document Intelligence & Reconciliation Platform — Frozen Architecture Specification

> **Product Identity:** Universal, multilingual AI Document Intelligence Engine with Financial Extraction & Reconciliation as its first specialized module.
> **Authoritative Assignment Spec:** `AI Engineer Task 1.3.pdf` (2 pages of content; page 3 blank).

---

## 1. Final Consistency Corrections Applied (Frozen)

### 1.1 Immutable Evidence & Human Corrections Lifecycle
- **`extraction_evidence` is strictly write-once (append-only).** Rows are never updated in-place to `HUMAN_CORRECTED`.
- Original extracted evidence preserves its original `verification_status` (`GROUNDED_EXACT`, `GROUNDED_FUZZY`, `UNGROUNDED`, `MISSING`), `original_text` (exact span from `raw_text`), `normalized_value`, `missing_reason`, `page_or_sheet_ref`, `row_index`, `bbox_json`, `extraction_method`, and `model_or_parser_version`.
- Human edits are written to **`manual_corrections`** (insert-only, supporting both header fields and line-item nested edits: `UPDATE_LINE`, `ADD_LINE`, `DELETE_LINE`) and **`audit_logs`** (enforced append-only via PostgreSQL `BEFORE UPDATE OR DELETE` trigger).
- **`financial_records` and `financial_line_items`** represent the **active mutable working projection** for a `document_version_id`, initialized from `extraction_results` and updated transactionally when `manual_corrections` are applied.
- **Current Verification State Derivation:** Computed deterministically at read time (or projection view) from the original `extraction_evidence.verification_status` + latest matching `manual_corrections` / `audit_logs` `HUMAN_VERIFIED` event for `(financial_record_id, target_row_id, field_path)`:
  - If a `manual_corrections` row exists for that field → effective verification status is `HUMAN_CORRECTED` (while original `extraction_evidence` remains untouched).
  - Else if an approval/verification event exists → `HUMAN_VERIFIED`.
  - Else → original `extraction_evidence.verification_status`.

### 1.2 Unknown vs. Explicit-Zero Financial Values
Monetary fields (`displayed_subtotal`, `net_subtotal`, `invoice_discount_amount`, `shipping_amount`, `additional_fees`, `credit_or_adjustment`, `tax_amount`, `total`) are **nullable** (`NUMERIC(18, 6)`), never defaulting missing/unknown values silently to `0.00`.

Every monetary component carries an explicit **presence state** (`ComponentPresence` enum stored in `extraction_results` / `financial_records.component_states_json`):
- **`ZERO_CONFIRMED`**: Document explicitly states `0.00` (e.g., `"Tax: $0.00"`, `"Shipping: Free / $0"`) and is grounded in source evidence.
- **`VALUE_EXTRACTED`**: Non-zero numeric value extracted from source.
- **`NOT_PRESENT`**: Field is absent from the document (represented as `null` in raw extraction; treated as neutral `0` in arithmetic *only* for optional additive charges like shipping/fees/discount when the document is complete and non-ambiguous).
- **`UNCERTAIN`**: Field was illegible, ambiguous, or failed extraction confidence (`null` value).

**Safe Arithmetic Gate:**
- Before asserting `TOTAL_ARITHMETIC_MISMATCH`, the validator checks whether required core components (`displayed_subtotal` or `line_items`, `tax_amount` if tax-exclusive, and `total`) are present and non-`UNCERTAIN`.
- If any required component or ambiguous charge is `UNCERTAIN`, or if `total`/`subtotal` are missing, the validator emits **`INSUFFICIENT_FINANCIAL_COMPONENTS`** (`WARNING` + `needs_review = True`) instead of a false `TOTAL_ARITHMETIC_MISMATCH`.

### 1.3 Mixed-Tax Validation & Currency-Specific Precision
- **Currency-Aware Decimal Precision:** Currency scale lookup (`JPY`, `KRW`, `VND` → `0` decimal places; `KWD`, `BHD`, `OMR`, `JOD`, `TND` → `3` decimal places; `USD`, `EUR`, `GBP`, `BDT`, `CNY`, `SAR`, `AED`, `INR`, etc. → `2` decimal places; default fallback `2`). Rounding tolerance scales with currency quantum (`2 * quantum`, e.g., `0.02` for 2-decimal, `2` for 0-decimal).
- **Tax-Exclusive (`EXCLUSIVE`):**
  `expected_total = displayed_subtotal - invoice_discount_amount + shipping_amount + additional_fees + tax_amount + credit_or_adjustment`
  *(Sign convention: `invoice_discount_amount >= 0` is subtracted; `credit_or_adjustment` negative `< 0` reduces total, positive `> 0` increases total; `is_credit_note=True` required for negative `total`.)*
- **Tax-Inclusive (`INCLUSIVE`):**
  `displayed_subtotal` already includes `tax_amount`.
  `expected_total = displayed_subtotal - invoice_discount_amount + shipping_amount + additional_fees + credit_or_adjustment` (never add `tax_amount` again).
  When `net_subtotal` is present or reliably derivable (`displayed_subtotal - tax_amount` without unsplit shipping tax), verify `net_subtotal + tax_amount == displayed_subtotal`.
- **Mixed / Unresolved Tax (`MIXED` or `UNKNOWN`):**
  - Validate individual line items (`qty * unit_price - line_discount == line_total`) only where line tax treatment is known.
  - Do **not** force a universal document-level formula across mixed inclusive/exclusive lines or separately taxed charges.
  - Emit **`TAX_MODE_AMBIGUOUS`** or **`INSUFFICIENT_FINANCIAL_COMPONENTS`** (`WARNING`, `needs_review = True`) when structure cannot be established deterministically.

### 1.4 Authoritative Active-Version Strategy
- **`documents.active_version_id`** is the **single authoritative active-version pointer**.
- `document_versions.is_active` is retained as a synchronized convenience flag updated inside the same DB transaction (`UPDATE document_versions SET is_active = FALSE WHERE document_id = ...; UPDATE document_versions SET is_active = TRUE WHERE id = :new_ver; UPDATE documents SET active_version_id = :new_ver`).
- `document_chunks` does **not** duplicate `is_active_version` state; all active search, RAG, page, classification, extraction, and financial queries join against `documents.active_version_id` (`WHERE chunk.version_id = doc.active_version_id`), unless `include_historical=true` is explicitly requested.
- `reconciliation_runs` stores exact `source_version_ids` and `target_version_ids`, and `reconciliation_findings` stores `source_version_id`, `target_version_id`, and `algorithm_version` so historical runs stay 100% reproducible after future reprocessing.

### 1.5 OCR Capability Verification (Separated from Language Detection)
- `detected_script` (`LATIN | BENGALI | ARABIC | CJK | MIXED | UNKNOWN`), `detected_language` (`en | bn | ar | zh | mixed | unknown`), and `language_confidence` (`FLOAT | NULL`) are distinct from OCR capability.
- `/api/v1/health` and `/api/v1/ready` reflect core API + PostgreSQL + Redis health.
- `/api/v1/health/capabilities` checks **actual installed OCR engines and language models**:
  - `Tesseract 5`: runs `tesseract --list-langs` and verifies exact packs (`eng`, `ben`, `ara`, `chi_sim`).
  - `RapidOCR`: verifies model files load and explicitly maps supported recognition scripts (never assuming loaded weights cover `bn` or unsupported scripts).
- Missing optional packs disable that OCR route and report `"unavailable"` in `/health/capabilities` without failing core readiness.

---

## 2. Database Schema (15 Tables)

### Universal Document Intelligence (8 Tables)
1. `documents` (`id`, `filename`, `file_ext`, `mime_type`, `file_size_bytes`, `sha256_hash`, `storage_path`, `active_version_id`, `page_count`, `detected_script`, `detected_language`, `language_confidence`, `category`, `status`, `error_code`, `error_message`, `created_at`, `updated_at`)
2. `document_versions` (`id`, `document_id`, `version_number`, `is_active`, `trigger_reason`, `pipeline_version`, `created_at`)
3. `processing_jobs` (`id`, `document_id`, `version_id`, `celery_task_id`, `job_type`, `status`, `total_units`, `completed_units`, `failed_units`, `attempt_count`, `duration_ms`, `tokens_prompt`, `tokens_completion`, `estimated_cost_usd`, `error_trace`, `started_at`, `completed_at`)
4. `document_pages` (`id`, `document_id`, `version_id`, `page_or_sheet_ref`, `page_index`, `extraction_route`, `ocr_engine`, `ocr_confidence`, `detected_script`, `detected_language`, `language_confidence`, `raw_text`, `normalized_text`, `status`, `error_message`)
5. `document_classifications` (`id`, `document_id`, `version_id`, `segment_ref`, `category`, `confidence_heuristic`, `classifier_source`, `rationale`, `created_at`)
6. `extraction_results` (`id`, `document_id`, `version_id`, `segment_ref`, `boundary_confidence`, `boundary_status`, `schema_type`, `raw_json`, `model_or_parser_version`, `prompt_version`, `confidence_heuristic`, `created_at`)
7. `extraction_evidence` *(Write-once)* (`id`, `extraction_result_id`, `document_id`, `version_id`, `field_path`, `original_text`, `normalized_value`, `missing_reason`, `page_or_sheet_ref`, `row_index`, `bbox_json`, `extraction_method`, `model_or_parser_version`, `verification_status`, `created_at`)
8. `document_chunks` (`id`, `document_id`, `version_id`, `page_or_sheet_ref`, `chunk_index`, `detected_language`, `raw_content`, `normalized_content`, `fts_vector`, `embedding`)

### Specialized Financial Intelligence (5 Tables)
9. `financial_records` (`id`, `document_id`, `version_id`, `extraction_result_id`, `source_location`, `record_subtype`, `invoice_number`, `normalized_invoice_number`, `invoice_date`, `supplier_name`, `normalized_supplier`, `customer_name`, `currency`, `displayed_subtotal`, `net_subtotal`, `invoice_discount_amount`, `shipping_amount`, `additional_fees`, `credit_or_adjustment`, `tax_amount`, `tax_mode`, `line_tax_mode`, `total`, `is_credit_note`, `component_states_json`, `confidence_heuristic`, `needs_review`, `review_status`, `created_at`, `updated_at`)
10. `financial_line_items` (`id`, `financial_record_id`, `line_index`, `description`, `quantity`, `unit_price`, `line_discount_amount`, `tax_amount`, `line_total`)
11. `validation_issues` (`id`, `financial_record_id`, `version_id`, `rule_code`, `severity`, `field_name`, `message`, `details_json`, `is_resolved`, `created_at`)
12. `reconciliation_runs` (`id`, `mode`, `algorithm_version`, `source_document_ids`, `target_document_ids`, `source_version_ids`, `target_version_ids`, `summary_json`, `created_at`)
13. `reconciliation_findings` (`id`, `run_id`, `source_record_id`, `target_record_id`, `source_version_id`, `target_version_id`, `algorithm_version`, `match_status`, `match_method`, `match_score`, `matched_invoice_number`, `field_diffs_json`, `evidence_json`, `explanation`, `review_status`)

### Shared Platform Governance (2 Tables — Trigger-Protected Append-Only)
14. `manual_corrections` (`id`, `financial_record_id`, `target_table`, `target_row_id`, `field_path`, `evidence_id`, `previous_value`, `corrected_value`, `reason`, `corrected_by`, `created_at`)
15. `audit_logs` (`id`, `entity_type`, `entity_id`, `version_id`, `action`, `actor`, `before_json`, `after_json`, `prev_entry_hash`, `entry_hash`, `created_at`)

---

## 3. Vertical-Slice Implementation Sequence

1. **Vertical Slice First:** PDF upload → magic-byte validation → digital/OCR extraction (raw + NFC normalized) → Invoice JSON + write-once `extraction_evidence` (`MISSING` / `GROUNDED_*`) → `Decimal` financial validation → HITL correction (`manual_corrections` + `audit_logs` trigger) → minimal Next.js Review UI.
2. **Format Expansion:** UTF-16-safe CSV structural validation, `.xlsx` zip-bomb inspection + multi-sheet `openpyxl`, legacy `.xls` (`xlrd`), multi-frame `TIFF` + OpenCV preprocessing, multi-signal PDF segmentation (`AMBIGUOUS_SEGMENT_BOUNDARY`).
3. **Reconciliation & Hybrid Search:** PDF-PDF & PDF-Excel versioned reconciliation + active-version `tsvector` + `pgvector` hybrid search & grounded RAG.
4. **Multilingual Eval, 1,000-Page Benchmarks & Polish:** Independent `en`/`bn`/`ar`/`zh` eval, 1,000-page digital + OCR/mixed + resume benchmark, complete 6-screen UI, docs, and walkthrough.
