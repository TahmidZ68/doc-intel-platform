# Final Demonstration Checklist

## 1. Pre-Demo Environment Check
- [ ] Start stack: `docker compose up -d` (ports `3002` frontend, `8002` API, `5434` Postgres, `6382` Redis via local `.env`; or default `3000`/`8000`/`5432`/`6379` on a clean machine).
- [ ] Confirm health & capabilities:
  - `GET http://localhost:8002/api/v1/ready` → `{"status":"ready","database":"connected","redis":"connected"}`
  - `GET http://localhost:8002/api/v1/health/capabilities` → `eng`, `ben`, `ara`, `chi_sim` runtime-verified.
- [ ] Optional: Set `LLM_API_KEY` in `.env` and restart `backend`/`worker` if demonstrating live OpenAI/Gemini structured outputs (keep blank for deterministic offline mode).

## 2. Live Walkthrough Flow (5–7 Minutes)
1. **Overview (`/`):** Show live document counts, open validation issues, and open reconciliation discrepancies.
2. **System Monitoring (`/monitoring`):** Show verified OCR capability cards (`en`, `bn`, `ar`, `zh`), Celery job durations, and `Reprocess (v+1)` control.
3. **Document Workspace (`/documents`):**
   - Upload mixed batch: digital PDF (with total mismatch), scanned PNG, multi-sheet `.xlsx`, UTF-16 `.csv`, and a spoofed `.pdf` (show instant `INVALID_FILE_SIGNATURE` rejection without crashing the batch).
   - Open document detail (`/documents/[id]`): toggle `raw_text` vs. NFC `normalized_text`, inspect `detected_script` vs. `detected_language`, and inspect version selector (`v1`, `v2`).
4. **Document Review (`/review` & `/review/[id]`):**
   - Inspect validation error (`TOTAL_ARITHMETIC_MISMATCH`) and `MISSING` field evidence (no invented quotes).
   - Edit `total` + save correction → show `needs_review` clears, `effective_verification_status` becomes `HUMAN_CORRECTED` while immutable `original_text` remains intact, and SHA-256 hash-chained `audit_logs` records the change.
5. **Reconciliation Workspace (`/reconcile`):**
   - Run `PDF_TO_EXCEL` and `PDF_TO_PDF` verification; highlight a deceptive matching-total discrepancy where `subtotal`/`tax` diverge; mark finding `RESOLVED`.
6. **Intelligent Search (`/search`):**
   - Run Hybrid Search (`RRF`) across active versions; ask *"What is the total amount across invoices?"* (`CALCULATED` + `EXPLICIT_IN_DOCUMENT`) and an out-of-scope question (`INSUFFICIENT_EVIDENCE`).
7. **Verification Artifacts:** Show `pytest -v backend/tests` (`34/34 passed`), `GET /api/v1/audit-logs/verify`, `eval/run_retrieval_eval.py`, `eval/run_evaluation.py` metrics, and `docs/EVALUATION_REPORT.md`.
