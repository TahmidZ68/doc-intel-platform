# Security & Hardening Audit Report

**Project:** Multilingual AI Document Intelligence & Reconciliation Platform  
**Audit Scope:** Secrets management, upload & parser safety, API/CORS/SQLi/XSS hardening, container configuration, and prompt-injection defenses.

---

## 1. Secrets & Repository Hygiene

- **Git Tracking & History Scan:** Ran `git log -p -S "gsk_"` and `git grep -n -E "gsk_|AIza|sk-[A-Za-z0-9]{20}"` across tracked files and Git history. **Zero** API keys or credentials exist in tracked files or commit history.
- **Runtime Configuration:** `.gitignore` ignores `.env`, `storage/`, virtual environments, build caches, and generated dataset binaries. `.env.example` contains placeholder/non-secret defaults only.
- **Action Item for Owner Before Public Release:** A live Groq API key (`gsk_...`) was pasted earlier in chat setup and placed locally in the gitignored `.env` file. Although never committed to Git, **rotate/revoke that development key in the Groq Console before public submission or production deployment**.

---

## 2. File Upload & Parser Safety

| Attack Vector | Control Implemented | Status |
|---|---|---|
| Spoofed file extensions (text/EXE renamed `.pdf`/`.jpg`/`.png`/`.tiff`/`.xls`/`.xlsx`) | Magic-byte binary signature validation in `app/universal/ingestion.py` (`%PDF-`, JPEG `FF D8 FF`, PNG, TIFF `II*`/`MM*`, OLE2 `D0 CF 11 E0`, ZIP `PK\x03\x04` + `[Content_Types].xml`) | Verified (`pytest`) |
| Path traversal filenames (`../../etc/evil.pdf`) | Normalized via `Path(filename).name`; stored on disk purely under random `uuid4().ext` inside configured `STORAGE_DIR` | Verified (`pytest`) |
| XLSX ZIP bombs / zip-entry floods | Pre-parse archive checks enforcing `MAX_ZIP_ENTRIES=2000`, `MAX_XLSX_UNCOMPRESSED_MB=200`, and `MAX_XLSX_COMPRESSION_RATIO=50` | Verified (`pytest`) |
| Oversized uploads / image decompression bombs | Enforces `MAX_FILE_MB=100`, Pillow/OpenCV bounded `MAX_IMAGE_PIXELS=50000000`, `MAX_PDF_PAGES=1500`, and `MAX_SPREADSHEET_ROWS=10000` | Verified |
| Encrypted / 0-page / corrupt PDFs | Explicit `ENCRYPTED_PDF_UNSUPPORTED`, `EMPTY_PDF`, and `CORRUPT_PDF` handling in `pdf_extractor.py` + `pipeline.py` (no infinite worker retries) | Verified (`pytest`) |
| Disguised binary as CSV / UTF-16 false positives | Encoding-first decode (`utf-16`, `utf-8-sig`, `charset_normalizer`), control-character check on decoded Unicode, CSV structural check | Verified (`pytest`) |

---

## 3. API, Database & Prompt-Injection Controls

- **SQL Injection:** All database queries in routes and `app/platform/search.py` use SQLAlchemy parameterized ORM expressions (`select(...)`, `.where(...)`, `.ilike(...)`), avoiding raw string interpolation.
- **CORS & HTTP Headers (`app/main.py`):**
  - Explicit origin allowlist from `CORS_ORIGINS` (`http://localhost:3000` default; `allow_credentials` automatically disabled if `*` is ever configured).
  - Security headers added to HTTP responses: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`.
  - Global exception handler returns `500 {"detail": "Internal server error"}` without leaking Python stack traces in API responses.
- **Prompt Injection Defense (`app/universal/extractor.py` & `app/platform/search.py`):**
  - Document text is escaped (`</untrusted_document_content>` -> `[/untrusted_tag]`) and isolated inside `<untrusted_document_content>...</untrusted_document_content>` with system instructions treating document content as untrusted data.
  - Strict Pydantic schema validation rejects unexpected types/arrays/empty payloads, and deterministic verbatim quote grounding flags ungrounded LLM claims (`UNGROUNDED`).
  - `/api/v1/search/ask` refuses unsupported questions cleanly with `status: "INSUFFICIENT_EVIDENCE"`.
- **Database Integrity & Audit Tamper Evidence:**
  - PostgreSQL triggers guard `extraction_evidence`, `manual_corrections`, and `audit_logs` against `UPDATE`/`DELETE`.
  - SHA-256 hash chaining in `audit_logs` is verifiable via `GET /api/v1/audit-logs/verify` (`verify_audit_hash_chain`), returning strict `valid`, `linear_chain_valid`, `cryptographic_hashes_valid`, `concurrent_forks`, `broken_entry_id`, and `reason`.
  - **Audit-Chain Investigation (`concurrent_forks=3`):**
    - Querying `docintel-postgres` confirmed all 3 forks (`2026-12-02 14:40:14`, `17:43:12`, `19:10:08` UTC, `97–132 ms` apart) are historical pre-lock concurrent Celery worker (`--concurrency=2`) `PROCESSED` entries that read the same `prev_entry_hash` before commit. Historical evidence in `audit_logs` was preserved untouched.
    - `append_audit_log` now acquires a PostgreSQL transaction-scoped advisory lock (`pg_advisory_xact_lock(918273645)`) before reading `last.entry_hash`. Subsequent concurrent 4-file Celery processing + UI edits grew `audit_logs` from `130` to `148` entries with **zero new forks** (`concurrent_forks` remained strictly `3`).
    - `verify_audit_hash_chain` was hardened so any non-linear fork returns `valid: False` and `linear_chain_valid: False` (never hiding forks behind `valid=True`) while keeping `cryptographic_hashes_valid: True` when every individual entry's SHA-256 matches its content.
    - Verified in unit tests (`test_audit_chain_sequential_tamper_delete_reorder_fork_and_advisory_lock`) across sequential writes, tampered payload, deleted middle entry, branch fork, timestamp-inverted reordering, and PostgreSQL advisory lock issuance.

---

## 4. Infrastructure & Deployment Prerequisites

- **Authentication & Rate Limiting (Not Implemented — Deployment Prerequisite):** Core API endpoints are unauthenticated and have no request rate-limiting middleware (scoped to local single-tenant demonstration). Before any multi-tenant or public internet deployment, add gateway/reverse-proxy or middleware rate limiting and authentication (JWT/OAuth/session).
- **Container Privileges (Hardened Non-Root Backend):** `backend/Dockerfile` creates a dedicated non-root user `appuser` (`UID 10001`, `GID 10001`), sets ownership on `/app` and `/data/storage`, preserves `/tmp` sticky permissions (`1777`), and executes FastAPI and Celery workers via `USER appuser`. (`frontend/Dockerfile` runner executes minimal Next.js standalone artifacts.)
- **Docker Port Exposure & Local Default Credentials:**
  - `docker-compose.yml` binds host-mapped PostgreSQL (`POSTGRES_HOST_PORT:-5432`) and Redis (`REDIS_HOST_PORT:-6379`) strictly to loopback (`127.0.0.1:`) so data stores are not exposed on non-local network interfaces by default.
  - Local Docker Compose defaults (`POSTGRES_USER=docintel`, `POSTGRES_PASSWORD=docintel`, `POSTGRES_DB=docintel`) are parameterized via environment variables in `.env`; always override database/Redis credentials via secret management before non-local hosting.
