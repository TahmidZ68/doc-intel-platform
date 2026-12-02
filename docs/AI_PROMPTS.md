# AI Prompts & AI-Assisted Development Disclosure

## 1. Production System Prompts Used in the Platform

### A. Structured Financial Extraction Prompt (`INVOICE_SYSTEM_PROMPT` in `backend/app/universal/extractor.py`)
- **Role:** Multilingual financial document extraction into strict Pydantic JSON (`ExtractedInvoiceLLM`).
- **Prompt-Injection Defense:** Uploaded text is wrapped inside `<untrusted_document_content>...</untrusted_document_content>` with closing tag sanitization and explicit instruction to treat document text strictly as untrusted data.
- **Anti-Hallucination Rules:**
  - `temperature=0.0`
  - Return `null` for missing or uncertain values; never guess or compute totals.
  - Provide verbatim `evidence_quotes` in original script/language (verified deterministically in Python via `verify_quote_grounding`).
  - Explicitly distinguish `ZERO_CONFIRMED`, `VALUE_EXTRACTED`, `NOT_PRESENT`, and `UNCERTAIN` in `component_presence`.
  - Sign convention: negative `credit_or_adjustment` reduces total; positive increases total.

### B. Grounded Conversational RAG Prompt (`answer_grounded_question` in `backend/app/platform/search.py`)
- **Role:** Answer natural-language queries strictly from SQL-calculated facts (`CALCULATED`) and retrieved document passages (`EXPLICIT_IN_DOCUMENT`).
- **Refusal Policy:** Returns `INSUFFICIENT_EVIDENCE` deterministically when retrieval yields no grounded evidence or SQL rows—never permitting ungrounded fabrication.

## 2. AI-Assisted Development Disclosure
- Architecture design, modular scaffolding, FastAPI/SQLAlchemy boilerplate, Next.js UI components, and initial `pytest` test fixtures were developed with AI coding assistance under principal engineering review and iterative architectural correction passes (including CSV UTF-16 validation, tax-inclusive arithmetic, write-once evidence immutability, active-version consistency, and runtime OCR capability probing).
- All tests and evaluation metrics reported in `docs/EVALUATION_REPORT.md` are executed locally against real code and generated fixtures—never fabricated.
