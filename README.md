# Multilingual AI Document Intelligence & Reconciliation Platform

A modular, format-agnostic **Universal Document Intelligence Engine** with **Financial Extraction, Deterministic Validation, and Cross-Document Reconciliation** as its first specialized domain module—built for `AI Engineer Task 1.3`.

## Key Architectural Highlights

1. **Universal Core vs. Specialized Financial Layer:** Ingestion, adaptive routing, multilingual detection, segmentation, and write-once `extraction_evidence` are decoupled from invoice/financial logic (`financial_records`, `Decimal` validation, PDF-PDF & PDF-Excel reconciliation).
2. **Immutable Evidence & Append-Only Audit:**
   - `extraction_evidence` is strictly write-once per processing version.
   - Missing fields store `verification_status = MISSING` with explicit `missing_reason` (`NOT_PRESENT_IN_SOURCE`, `ILLEGIBLE_OCR`, etc.)—never fabricated values.
   - Human edits (header and line-item patches) write to `manual_corrections` and update the active projection (`financial_records`), while PostgreSQL triggers enforce append-only immutability on `audit_logs`, `manual_corrections`, and `extraction_evidence`.
3. **Version-Aware Reprocessing:** `documents.active_version_id` is the authoritative active-version pointer. Reprocessing creates version `N+1` without overwriting historical pages, chunks, extractions, or past `reconciliation_runs`.
4. **Mathematically Sound `Decimal` Financial Validation:** Explicitly distinguishes `ZERO_CONFIRMED`, `VALUE_EXTRACTED`, `NOT_PRESENT`, and `UNCERTAIN`; handles `EXCLUSIVE`, `INCLUSIVE`, and `MIXED` tax structures, discounts, shipping, fees, signed `credit_or_adjustment`, and currency-specific decimal precision (`JPY` 0, `USD`/`EUR`/`BDT` 2, `KWD` 3).
5. **Multilingual Foundation (`en`, `bn`, `ar`, `zh`):** Separates `detected_script`, `detected_language`, and `language_confidence`; preserves `raw_text` separate from Unicode NFC `normalized_text`; renders RTL (`dir="auto"`) safely; verifies installed OCR language packs via `/api/v1/health/capabilities`.

## Quick Start (Docker Compose)

```bash
cp .env.example .env
# Optional: set LLM_API_KEY for live OpenAI/Gemini structured extraction & embeddings
# Leave blank to run with deterministic fallback extractors & hash embeddings

docker compose up --build
```

- **Frontend Workbench:** `http://localhost:3000`
- **Backend OpenAPI / Swagger:** `http://localhost:8000/docs`
- **Capabilities Check:** `http://localhost:8000/api/v1/health/capabilities`

## Local Development & Tests

```bash
cd backend
python -m venv .venv
# Activate venv, then:
pip install -r requirements.txt
pytest -v
```

## Reproducible Evaluation & 1,000-Page Benchmark

```bash
python eval/generate_eval_dataset.py
python eval/run_evaluation.py
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md), [docs/AI_PROMPTS.md](docs/AI_PROMPTS.md), and [docs/EVALUATION_REPORT.md](docs/EVALUATION_REPORT.md).
