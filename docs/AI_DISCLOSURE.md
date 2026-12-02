# AI Disclosure, Prompts & Guardrails

**Platform:** Multilingual AI Document Intelligence & Reconciliation Platform

---

## 1. Runtime LLM & Embedding Usage

- **Structured Extraction LLM (`backend/app/universal/extractor.py`):**
  - Supports OpenAI-compatible providers (`openai`, `gemini` via OpenAI endpoint, `groq` tested with `openai/gpt-oss-20b`).
  - Uses `INVOICE_SYSTEM_PROMPT` (`temperature=0.0`) with prompt-injection isolation (`<untrusted_document_content>...</untrusted_document_content>` + closing tag sanitization).
  - Enforces strict JSON object parsing (`json_object` fallback when `json_schema` is unavailable) and rejects empty/non-dict responses cleanly.
  - Verifies non-null fields deterministically against source text (`verify_quote_grounding` in `app/universal/evidence.py`), marking unsupported extractions `UNGROUNDED` and routing to human review.
  - When `LLM_API_KEY` is blank, switches cleanly to `_deterministic_invoice_fallback` (offline mode).

- **Grounded RAG Question Answering (`answer_grounded_question` in `backend/app/platform/search.py`):**
  - Separates SQL aggregations (`CALCULATED`) from retrieved document snippets (`EXPLICIT_IN_DOCUMENT`) and optional LLM synthesis (`AI_INTERPRETATION`).
  - Deterministically returns `status: "INSUFFICIENT_EVIDENCE"` when no matching SQL facts or grounded passages exist.

- **Embeddings Honest Disclosure:**
  - When `EMBEDDING_API_KEY` (or a provider supporting `/embeddings`) is unavailable (such as Groq free tier), vector indexing/search uses a deterministic 1536-dimensional SHA-256 hash projection (`_deterministic_hash_embedding`). It is **not** a neural semantic model and does not capture paraphrases lacking shared tokens.

---

## 2. AI-Assisted Development Disclosure

- AI coding assistance was used iteratively during architecture refinement, backend/frontend scaffolding, test authoring, security auditing, and documentation consolidation.
- All code behavior, database constraints/triggers, evaluation scripts, API endpoints, and UI routes were verified empirically against real local executions (`pytest`, `next build`, `eval/*`, and Docker Compose). See `docs/AI_PROMPTS.md` for full prompt specifications.
