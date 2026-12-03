# Empirical Evaluation & Integration Verification Report

> **Project Assessment Scope:** Locally integrated, tested multilingual AI document intelligence MVP with financial validation, versioned evidence tracking, append-only audit governance, asynchronous Celery processing, and PDF-PDF / PDF-Excel reconciliation—evaluated using **programmatically generated synthetic/rendered fixtures** (`eval/generate_eval_dataset.py` and `eval/verify_live_stack.py`).

---

## Prominent Limitations & Disclosures

1. **LLM Extraction (Verified Live via Groq) vs. Embeddings (Deterministic Fallback):**
   - **Live LLM Verification:** Structured extraction and RAG answer synthesis were verified end-to-end against **Groq (`openai/gpt-oss-20b`)** via `https://api.groq.com/openai/v1` (`eval/run_groq_eval.py` and `eval/verify_live_stack.py`).
   - **Embeddings Fallback:** Groq does not host a text `/embeddings` endpoint (`404 NotFoundError`); therefore, semantic vector search used **deterministic hash fallback embeddings** (`EMBEDDING_API_KEY` unset). Dense neural embeddings (`text-embedding-3-small` / OpenAI / Gemini) remain unverified until an embedding API key is supplied.
   - **Offline Baseline Preserved:** Part A preserves the earlier `LLM_API_KEY=""` deterministic offline baseline alongside the new live Groq metrics in Part D.
2. **Synthetic Fixtures & Small Sample Sizes:**
   - All evaluation files are generated fixtures rather than real production vendor documents; exact `n` denominators are reported for every metric.
   - `confidence_heuristic_v1` remains an uncalibrated provisional triage heuristic.
3. **SQLite Unit Tests vs. PostgreSQL Live Integration:**
   - The `38` automated `pytest` tests run against an isolated **SQLite** test DB (`run_tasks_eager=true`), while live integration checks (`eval/verify_live_stack.py` and the Release Gate workflow verification) ran against real **PostgreSQL 16 + `pgvector` + Redis + Celery + Next.js** inside Docker Compose.
4. **Memory Measurement Distinction:**
   - `tracemalloc` numbers reflect **Python heap allocations only** (excluding native C/ONNX/PyMuPDF buffers).
   - `docker stats --no-stream` numbers reflect **observed container RSS snapshots at measurement time**, not continuous peak RSS across the entire workload.

---

## Part A — Offline Evaluation Suite (`eval/results/offline_eval_results.json`)

### 1. Sample Denominators (`29` Total Generated Samples)

| Evaluation Group | Count (`n`) | Included In Denominator | Purpose |
|---|---:|---|---|
| Digital PDFs | 10 | `20/20` pipeline success; digital accuracy (`n=10`) | Single-page digital invoice extraction |
| Scanned Images & Scanned PDFs | 8 | `20/20` pipeline success; scanned accuracy (`n=8`) | 6 images (`PNG`, `JPG`, `TIFF`, incl. 2.5° rotation) + 2 rasterized PDFs |
| Spreadsheets | 2 | `20/20` pipeline success; reconciliation check | Multi-row `.xlsx` + UTF-16 `.csv` (with raw `\x00` bytes) |
| Corrupt / Negative Files | 3 | `3/3` ingestion rejection | Spoofed `.pdf`, 0-byte `.png`, binary-corrupt `.csv` |
| Multilingual Text Fixtures | 4 | Per-language text eval (`n=1` each) | `en`, `bn`, `ar`, `zh` script/language detection & digit normalization |
| Benchmark PDFs | 2 | Throughput benchmarks only | `benchmark_20p_scanned.pdf` (`20p`) + `benchmark_1000_pages.pdf` (`1000p`) |
| **Total** | **29** | — | — |

### 2. Ingestion, Reliability & Speed

- **Corrupt / Spoofed Rejection:** `3 / 3` (`100%`) blocked before parsing.
- **Ordinary Valid Pipeline Success / Failure:** `20 / 20` (`100%` success, `0` unexpected failures).
- **Average Processing Time per Document (Separated by Modality):**
  - Digital PDF (`n = 10`): **`0.0811 s`**
  - Spreadsheet (`n = 2`): **`0.7949 s`**
  - Scanned Image / Scanned PDF (`n = 8`, CPU RapidOCR): **`6.2918 s`**

### 3. Field-Level & Invoice-Level Extraction Accuracy (Digital vs. Scanned Separated)

| Field | Digital PDF (`n = 10`) | Scanned / OCR (`n = 8`) |
|---|---:|---:|
| `invoice_number` | `1.000` (10/10) | `1.000` (8/8) |
| `invoice_date` | `1.000` (10/10) | `1.000` (8/8) |
| `supplier_name` | `1.000` (10/10) | `0.875` (7/8) |
| `customer_name` | `1.000` (10/10) | `0.625` (5/8) |
| `currency` | `1.000` (10/10) | `1.000` (8/8) |
| `displayed_subtotal` | `1.000` (10/10) | `1.000` (8/8) |
| `tax_amount` | `1.000` (10/10) | `1.000` (8/8) |
| `total` | `1.000` (10/10) | `1.000` (8/8) |
| **Invoice Exact Match (All 8 Fields)** | **`1.000` (10/10)** | **`0.625` (5/8)** |

**OCR Confidence vs. Extraction Accuracy:**
- On `benchmark_20p_scanned.pdf`, mean RapidOCR token confidence was **`0.9881`**, while invoice exact-match across the 8 scanned samples was **`0.625`**.
- **Interpretation:** OCR engine confidence measures per-line recognition certainty on detected blobs—not downstream semantic field extraction correctness (e.g., rotated `"Bill To: Metro Retail"` spacing artifacts broke regex label matching on `customer_name` even when numeric totals/taxes were `100%`). OCR confidence must never be equated with calibrated extraction accuracy.

### 4. Offline Multilingual Text Fixtures (`n = 1` per language)

| Language | Tested Scope (`n`) | Script Detected | Language Detected | Extracted Inv # | Extracted Total | Currency |
|---|---:|---|---|---|---|---|
| English (`en`) | Text (`n = 1`) | `LATIN` | `en` (match) | `INV-EN-1` | `110.00` | `USD` |
| Bengali (`bn`) | Text (`n = 1`) | `BENGALI` | `bn` (match) | `BN-2026-01` | `1250.00` *(from `১২৫০.০০`)* | `BDT` |
| Arabic (`ar`) | Text (`n = 1`) | `ARABIC` | `ar` (match) | `AR-2026-01` | `500.00` *(from `٥٠٠.٠٠`)* | `SAR` |
| Chinese (`zh`) | Text (`n = 1`) | `CJK` | `zh` (match) | `ZH-2026-01` | `1130.00` | `CNY` |

### 5. Offline Reconciliation & Throughput Benchmarks

- **Reconciliation (`PDF ↔ Excel`, `n = 2` pairs):** `1` exact match (`INV-DIG-001`), `1` discrepancy (`INV-DIG-002` — matching total `220.00`, caught diverged subtotal/tax).
- **1,000-Page Digital PDF (`benchmark_1000p_digital`):** `1,000` pages streamed & segmented into `1,000` segments in **`36.458 s`** (**`1,645.7 pages/min`**), **`9.85 MB`** peak Python `tracemalloc` memory.
- **20-Page Scanned OCR PDF (`benchmark_20p_scanned`):** `20` pages in **`83.244 s`** (**`14.4 pages/min`** CPU RapidOCR, mean OCR confidence `0.9881`), **`177.3 MB`** peak Python `tracemalloc` memory.

---

## Part B — Live Docker Compose Integration Verification (`eval/results/live_stack_results.json`)

Executed against all 5 Linux containers (`pgvector/pgvector:pg16`, `redis:7-alpine`, `FastAPI`, `Celery worker`, `Next.js 15`).

### 1. Database Migrations, Immutability Triggers & Container RSS Snapshot
- **Alembic Migration:** `0001_initial_schema` applied cleanly (`16` public tables = 15 schema tables + `alembic_version`; `pgvector` active).
- **PostgreSQL Immutability Triggers (Direct `psycopg` tests):** `UPDATE` and `DELETE` on `audit_logs`, `manual_corrections`, and `extraction_evidence` were **BLOCKED** at the database layer (`append-only; UPDATE/DELETE operations are prohibited`).
- **Observed Container RSS Snapshot (`docker stats --no-stream`, post-workload snapshot—not continuous peak RSS):**
  - `docintel-postgres`: `61.55 MiB`
  - `docintel-redis`: `7.746 MiB`
  - `docintel-backend`: `225.0 MiB`
  - `docintel-worker`: `319.6 MiB`
  - `docintel-frontend`: `36.79 MiB`

### 2. Async Celery Pipeline, Versioning, Reconciliation & Next.js Integration
- **Celery Background Processing:** 5/5 valid uploads (`live_pdf_1.pdf`, `live_pdf_2.pdf`, `live_ledger.xlsx`, `live_utf16.csv`, `live_scan.png`) completed via Celery worker UUIDs (`117 ms`–`9,192 ms`); `corrupt_live.pdf` rejected (`INVALID_FILE_SIGNATURE`).
- **Correction & Reprocessing:** Header correction cleared `TOTAL_ARITHMETIC_MISMATCH` while retaining `DUPLICATE_INVOICE` against `live_pdf_2.pdf`, and cleared `needs_review=false` on a unique invoice. Reprocessing created `version 2`, updated `documents.active_version_id`, preserved `version 1`, and active search returned only `version 2`.
- **Reconciliation & RAG:** `PDF_TO_PDF` caught `1` discrepancy (`discrepancies: 1`); `PDF_TO_EXCEL` achieved `1` exact match (`exact_matches: 1`); `/api/v1/search/ask` returned `ANSWERED`.
- **Frontend & CORS:** All 6 Next.js routes (`/`, `/documents`, `/review`, `/reconcile`, `/search`, `/monitoring`) returned `HTTP 200`, and preflight `CORS` returned `200` for `http://localhost:3002`.

### 3. Multilingual Docker OCR Verification & Arabic Root-Cause Resolution

- **Arabic OCR Investigation (`eval/arabic_debug/`):**
  1. Initial failure on `pillow_unshaped_ar.png` was traced to Windows Pillow rendering **unshaped, backwards isolated Arabic glyphs** when `libraqm`/HarfBuzz is absent.
  2. When tested against a properly shaped RTL fixture (`shaped_rtl_ar.png` rendered via Chrome RTL HTML), `RapidOCR` misread Arabic as Latin lookalikes (`lU gl yé`) with a deceptive `0.8215` confidence, bypassing fallback.
  3. **Fix:** Added clean script sanity gating + Tesseract OSD (`image_to_osd`) routing in `app/universal/ocr_engine.py`, single-pass `image_to_data` reconstruction, and invisible Unicode Bidi marker stripping (`\u200e`/`\u200f`) in `normalized_text` (preserving `raw_text` untouched).
- **Chinese Mixed-Script Refinement:** Separated `primary_script` from `secondary_scripts` in `app/universal/language.py` so invoices containing Latin codes (`ZH-101`, `CNY`) retain `detected_script = CJK` and `detected_language = zh`.

**Live Docker Multilingual OCR Results (`n = 1` rendered PNG per language, no hint):**

| Language (`n=1`) | Auto-Routed Engine | OCR Conf | Script / Language Detected | Extracted Inv # | Extracted Total | Currency | Raw Text Status |
|---|---|---:|---|---|---|---|---|
| English (`en`) | `rapidocr` | `0.9911` | `LATIN` / `en` | `INV-ML-EN-1` | `150.000000` | `USD` | Exact |
| Bengali (`bn`) | `tesseract:ben+eng` | `0.7543` | `BENGALI` / `bn` | `BN-101` | `1250.000000` | `BDT` | Extracted invoice #, total, currency cleanly (missed top header line) |
| Arabic (`ar`) | `tesseract:ara+eng` | `0.9094` | `ARABIC` / `ar` | `AR-101` | `575.000000` | `SAR` | Exact logical Arabic (`شركة النور للتجارة`, `رقم الفاتورة: AR-101`, `الإجمالي: 575.00`) |
| Chinese (`zh`) | `rapidocr` | `0.9936` | `CJK` / `zh` | `ZH-101` | `1130.000000` | `CNY` | Exact (`华兴科技有限公司`, `发票号:ZH-101`, `总计:1130.00`) |

---

## Part C — Automated Test Suite & Retrieval Benchmark Summary

- **`pytest -v backend/tests`:** **38 / 38 passed** (`43.74s`, SQLite test DB; includes real BIFF8 `.xls` upload & mapping, hidden/merged/empty/row-capped `.xlsx`, encrypted/corrupt PDF rejection, path-traversal filename sanitization, multi-page scanned PDF & multi-line-item PDF extraction, line-item arithmetic mismatch validation, `PDF_TO_PDF` API reconciliation, mocked Groq `json_object` fallback + empty/malformed/429 retry handling, prompt-injection delimiter test, zero-confirmed/credit-note validation, mid-pipeline DB rollback recovery, and strict audit-chain tests covering sequential writes, tampering, deletion, branch fork, timestamp reordering, and PostgreSQL advisory lock verification).
- **`next build`:** Compiled and typechecked cleanly (`9/9` routes).
- **Small Synthetic Retrieval Benchmark (`eval/run_retrieval_eval.py` -> `eval/results/retrieval_eval.json`):**
  - **Scope Limitation:** Small synthetic benchmark (`8` synthetic multilingual financial documents across `en`, `bn`, `ar`, `zh`, invoice, PO, receipt, `.xlsx` ledger; `10` labeled queries including negative filter queries)—intended as a regression smoke benchmark, not large-scale open-domain retrieval evaluation.
  - **Hash Embeddings vs. Neural Semantic Embeddings:** Evaluated under `deterministic_sha256_hash_projection_1536d` (token-hash fallback because Groq lacks `/embeddings`), **not** dense pretrained neural semantic embeddings; scores reflect token overlap + metadata filters, not semantic paraphrase generalization.
  - **Measured Scores:** `keyword` (`Recall@5 = 1.0`, `Precision@5 = 1.0`, `MRR = 1.0`), `semantic` *(hash projection)* (`Recall@5 = 1.0`, `Precision@5 = 1.0`, `MRR = 1.0`), `hybrid` (`Recall@5 = 1.0`, `Precision@5 = 1.0`, `MRR = 1.0`), `negative_filter_exact_empty_rate = 1.0`.

---

## Part D — Live Groq LLM Evaluation (`llm:groq:openai/gpt-oss-20b`)

Executed with real API calls against Groq (`openai/gpt-oss-20b`) using `eval/run_groq_eval.py` (`eval/results/groq_live_eval.json`), `eval/run_groq_smoke.py` (`eval/results/groq_smoke_results.json`), and live Docker Compose (`eval/results/live_groq_stack_results.json`).

### 1. Targeted Release-Gate Groq Smoke Test (`eval/results/groq_smoke_results.json`)
- **Total Measured Token Usage (6 live calls):** `4,941` prompt + `7,814` completion (`12,755` total tokens; `llm:groq:openai/gpt-oss-20b`).

| Case | Outcome | Time (`s`) | Tokens (`p / c`) | Observed Extraction / Failure Behavior |
|---|---|---:|---:|---|
| Digital PDF (`digital_inv_01.pdf`) | `OK` | `9.077` | `842 / 1407` | `INV-DIG-001`, `Vendor Digital 1 Corp`, `Client Alpha 1`, `110.0 USD` |
| Scanned Image OCR (`scan_inv_01.png`) | `OK` | `2.167` | `821 / 1401` | `INV-SCN-001`, `Scan Supply 1 Ltd`, `Metro Retail`, `287.5 USD` |
| Bengali (`multilingual_bn.txt`) | `OK` | `2.087` | `818 / 1389` | `BN-2026-01`, `পদ্মা এন্টারপ্রাইজ`, `১২৫০.০০ BDT` |
| Arabic (`multilingual_ar.txt`) | `OK` | `2.135` | `815 / 1370` | `AR-2026-01`, `شركة النور`, `٥٠٠.٠٠ SAR` |
| Chinese (`multilingual_zh.txt`) | `OK` | `1.670` | `828 / 1041` | `ZH-2026-01`, `华兴科技有限公司`, `1130.0 CNY` |
| Missing Customer Field | `OK` | `11.024` | `817 / 1206` | `INV-NO-CUST-77`, `customer_name: null`, `missing_reasons.customer_name = NOT_PRESENT_IN_SOURCE` |
| Unavailable LLM Endpoint (`127.0.0.1:1`) | `FAILED_SAFELY_RAISED` | `14.767` | — | `APITimeoutError` raised cleanly without fabricating fallback values |
| Malformed LLM JSON (`{not_valid_json`) | `FAILED_SAFELY_RAISED` | — | — | `JSONDecodeError` raised cleanly without silent coercion |

### 2. Labeled Dataset Extraction (`eval/results/groq_live_eval.json`, `n = 22` extraction samples)
- **Measured Token Usage:** `18,262` prompt tokens + `30,434` completion tokens (`48,696` total tokens; `$0.00` on Groq free tier).
- **Digital PDF (`n = 10`):** **`1.000`** (`10/10`) exact invoice match across all 8 fields (`avg_time = 14.7049 s/doc` including free-tier rate-limit pacing).
- **Scanned / OCR (`n = 8`, RapidOCR + Groq):** **`0.625`** (`5/8`) exact invoice match (`1.000` on `invoice_number`, `invoice_date`, `currency`, `displayed_subtotal`, `tax_amount`, `total`; `0.875` `supplier_name`; `0.625` `customer_name` — confirming the 3 scanned misses originate from rotated image OCR artifacts rather than LLM parsing).
- **Multilingual Text Extraction (`n = 1` per language):**
  - `en`: `INV-EN-1`, `Northwind Traders`, `110.00 USD` (`814p / 1,081c` tokens)
  - `bn`: `BN-2026-01`, `পদ্মা এন্টারপ্রাইজ`, `1250.00 BDT` (`818p / 858c` tokens)
  - `ar`: `AR-2026-01`, `شركة النور`, `500.00 SAR` (`815p / 1,744c` tokens)
  - `zh`: `ZH-2026-01`, `华兴科技有限公司`, `1130.00 CNY` (`828p / 1,197c` tokens)

### 3. Live Docker Stack with Groq (`eval/results/live_groq_stack_results.json`)
- **PDF & Image Celery Jobs:** `live_pdf_1.pdf` (`837p / 1,273c`), `live_pdf_2.pdf` (`837p / 1,405c`), `live_scan.png` (`815p / 1,006c`) completed via Groq `openai/gpt-oss-20b`.
- **Spreadsheet Bypass Verified:** `live_ledger.xlsx` (`519 ms`) and `live_utf16.csv` (`164 ms`) consumed **`0` LLM tokens**.
- **Multilingual Live Docker OCR + Groq (`en`, `bn`, `ar`, `zh`):** All 4 rendered PNGs routed to OCR (`rapidocr` / `tesseract:ben+eng` / `tesseract:ara+eng`), classified into correct primary script/language, and extracted exact invoice numbers, totals, and currencies via `llm:groq:openai/gpt-oss-20b`.

---

## Part E — Archived Verification Artifacts & Evidence Boundary
- `eval/results/pytest_results.txt` — **`38 / 38` passed in `43.74s`** *(Tested — SQLite unit/API suite)*
- `eval/results/groq_smoke_results.json` — Targeted 7-case Groq release-gate smoke *(Runtime Verified)*
- `eval/results/retrieval_eval.json` — Labeled retrieval benchmark under hash embeddings *(Empirically Benchmarked)*
- `eval/results/offline_eval_results.json` — Offline deterministic evaluation & 1,000p/20p benchmarks *(Empirically Benchmarked)*
- `eval/results/groq_live_eval.json` — Live Groq `openai/gpt-oss-20b` 22-sample extraction benchmark *(Empirically Benchmarked)*
- `eval/results/live_groq_stack_results.json` — Complete live Docker Compose + Groq + Postgres triggers verification JSON *(Runtime Verified)*
- `eval/results/docker_stats_snapshot.txt` — Observed container RSS snapshot *(Runtime Verified)*
- **Not Yet Validated:** Dense neural `/embeddings` API retrieval, real external vendor datasets, and multi-tenant production auth/rate-limiting.
