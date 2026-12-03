# Multilingual AI Document Intelligence & Reconciliation Platform

Locally integrated, modular full-stack prototype combining a **Universal Document Engine** (digital/scanned PDF, JPG, PNG, TIFF, XLSX, BIFF8 XLS, CSV across English, Bengali, Arabic, and Chinese) with a **Financial Intelligence, Validation & Cross-Reconciliation Workbench**.

---

## Key Capabilities

- **Multi-Format & Safety-Hardened Ingestion:** Magic-byte validation (`PDF`, `JPG/JPEG`, `PNG`, `TIFF`, `XLSX`, `XLS`, `CSV`), encoding-first UTF-16/Latin-1/UTF-8 CSV handling, XLSX zip-bomb limits, path-traversal filename sanitization, and clean `ENCRYPTED_PDF_UNSUPPORTED` / `CORRUPT_PDF` / `SPREADSHEET_ROW_LIMIT_EXCEEDED` guards.
- **Adaptive Multilingual OCR & Script Detection:** Streams large PDFs page-by-page (`1,000`+ pages within bounded memory), separates `primary_script` from `secondary_scripts`, routes Latin/CJK to RapidOCR and Bengali/Arabic (+ script-gated fallback) to Tesseract (`eng`, `ben`, `ara`, `chi_sim`), and preserves `raw_text` separately from Unicode-normalized `normalized_text`.
- **Hybrid Structured Extraction (Groq / OpenAI-Compatible + Deterministic Fallback):** Uses strict JSON schema / `json_object` extraction (verified live against Groq `openai/gpt-oss-20b`), isolates document text in `<untrusted_document_content>` against prompt injection, rejects empty/malformed responses, and falls back deterministically when `LLM_API_KEY` is blank.
- **Decimal Financial Arithmetic & Reconciliation:** Explicitly tracks tax-inclusive vs. tax-exclusive vs. mixed tax modes, discounts, shipping, fees, credit notes, `ZERO_CONFIRMED` vs. `NOT_PRESENT` vs. `UNCERTAIN`, currency-aware tolerances (`JPY` 0-decimal vs. 2-decimal), and PDF-to-PDF / PDF-to-Excel line-level reconciliation.
- **Versioned Provenance & Immutable Audit Governance:** Separates write-once `extraction_evidence`, append-only `manual_corrections`, and SHA-256 hash-chained `audit_logs` (guarded by PostgreSQL triggers + `GET /api/v1/audit-logs/verify`) from mutable active projections and version-aware reprocessing (`v1`, `v2`, ...).
- **Hybrid Search & Grounded RAG Q&A:** Combines keyword ranking, vector similarity (`pgvector` / deterministic SHA-256 hash fallback when `/embeddings` is unavailable), financial metadata filters (`invoice_number`, `date_from`, `date_to`, `min_amount`, `max_amount`, `supplier`, `language`, `category`, `needs_review`), and `/api/v1/search/ask` returning `CALCULATED`, `EXPLICIT_IN_DOCUMENT`, `AI_INTERPRETATION`, or `INSUFFICIENT_EVIDENCE`.

---

## Architecture Overview

| Layer | Stack | Location |
|---|---|---|
| Frontend UI | Next.js 15, React, TypeScript, Tailwind CSS v3 | `frontend/` |
| Backend API | FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic | `backend/app/api/`, `backend/app/db/` |
| Document Engine | PyMuPDF, RapidOCR, Tesseract, OpenPyXL, xlrd, pandas | `backend/app/universal/` |
| Financial Domain | Decimal Validator, Line-Item Reconciliation, Anomaly Checks | `backend/app/financial/` |
| Background Workers | Celery + Redis | `backend/app/workers/` |
| Database | PostgreSQL 16 + `pgvector` | `backend/alembic/`, `docker-compose.yml` |

---

## Quick Start (Docker Compose)

1. Configure environment variables:
   ```bash
   cp .env.example .env
   ```
   Optional: set `LLM_PROVIDER=groq`, `LLM_BASE_URL=https://api.groq.com/openai/v1`, `LLM_MODEL=openai/gpt-oss-20b`, and `LLM_API_KEY=<your_key>` in `.env` (leave blank for deterministic offline extraction).

2. Start all services (`postgres`, `redis`, `backend`, `worker`, `frontend`):
   ```bash
   docker compose up -d --build
   ```

3. Verify readiness & OCR language packs:
   ```bash
   curl http://localhost:8000/api/v1/ready
   curl http://localhost:8000/api/v1/health/capabilities
   ```
   *(If running with custom ports in `.env`, e.g., `BACKEND_HOST_PORT=8002` / `FRONTEND_HOST_PORT=3002`, adjust URLs accordingly.)*

---

## Local Development, Migrations & Verification Commands

```bash
# Database migrations (against PostgreSQL)
cd backend
alembic upgrade head

# Automated backend regression suite (38 tests, isolated SQLite test DB)
pytest -v backend/tests

# Frontend production build check (Next.js 15)
cd ../frontend && npm run build

# Offline dataset evaluation & small synthetic retrieval benchmark
python eval/run_evaluation.py
python eval/run_retrieval_eval.py
```

---

## Summary of Observed Verification Results (Implemented vs. Validated)

- **Tested — Backend Automated Suite (`pytest -v backend/tests`):** **`38 / 38` passed** in `43.74s` against an isolated SQLite test DB.
- **Built & Typechecked — Frontend (`npm run build`):** Compiled cleanly across **`9 / 9` routes**.
- **Empirically Benchmarked — Small Synthetic Retrieval Benchmark (`eval/run_retrieval_eval.py`):** `Recall@5 = 1.0`, `Precision@5 = 1.0`, `MRR = 1.0` across a small **10-query / 8-document synthetic corpus** (`deterministic_sha256_hash_projection_1536d` hash-based vector fallback—**not** neural semantic embeddings).
- **Empirically Benchmarked — Live Groq Extraction (`openai/gpt-oss-20b`, `eval/run_groq_eval.py` & `eval/run_groq_smoke.py`):** `10 / 10` Digital PDF exact match (`n=10`), `5 / 8` Scanned/OCR exact match (`n=8`, where rotated image OCR errors lowered `customer_name`/`supplier_name` even when mean OCR token confidence was high elsewhere—OCR engine confidence != extraction accuracy), plus targeted 7-case multilingual/error smoke pass.
- **Runtime Verified — Docker Stack (`PostgreSQL 16 + Celery + Redis + FastAPI + Next.js`):** Non-root backend/worker execution (`appuser`), database immutability triggers blocking `UPDATE`/`DELETE` on `audit_logs`, `manual_corrections`, and `extraction_evidence`, `pg_advisory_xact_lock` preventing new concurrent audit forks (`0` new forks across post-lock writes while preserving `3` historical pre-lock forks), PDF-PDF, PDF-Excel, OCR (`en`/`bn`/`ar`/`zh`), and browser UI routes verified live.

---

## Key Limitations

- **Embeddings Fallback:** Groq does not provide a hosted `/embeddings` endpoint (`404`); unless `EMBEDDING_API_KEY` is configured for a provider offering dense neural embeddings, semantic vector search uses deterministic SHA-256 hash projection (`1536d`) and relies primarily on token overlap rather than paraphrase similarity.
- **Synthetic Benchmark Fixtures:** Evaluation datasets (`eval/`) are generated/rendered fixtures rather than private enterprise production invoices.
- **Auth Scope:** Endpoints do not enforce user login/rate-limiting by default and require a reverse proxy/gateway auth layer before multi-tenant internet exposure (see `docs/SECURITY_AUDIT.md`).

---

## Documentation Index

- [Architecture Overview](docs/ARCHITECTURE.md)
- [Database Schema & Immutability](docs/DATABASE_SCHEMA.md)
- [Empirical Evaluation Report](docs/EVALUATION_REPORT.md)
- [Security & Hardening Audit](docs/SECURITY_AUDIT.md)
- [Final Completion Audit (Phase 0)](docs/FINAL_COMPLETION_AUDIT.md)
- [AI Disclosure & Prompts](docs/AI_DISCLOSURE.md) · [Detailed Prompts](docs/AI_PROMPTS.md)
- [Live Demo Checklist](docs/DEMO_CHECKLIST.md)
- [Oracle Always Free Deployment Guide](docs/DEPLOYMENT_ORACLE.md)
- [Final Submission Readiness Report](docs/FINAL_SUBMISSION_READINESS_REPORT.md)
