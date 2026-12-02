from __future__ import annotations

import hashlib
import math
import re
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import Document, DocumentChunk, FinancialRecord, ValidationIssue
from app.universal.language import normalize_unicode_text


def chunk_text_segments(
    pages: list[tuple[str, str, str, str]],
    chunk_chars: int = 1600,
    overlap_chars: int = 200,
) -> list[dict[str, Any]]:
    """Split page (ref, lang, raw_text, norm_text) entries into searchable chunks."""
    chunks: list[dict[str, Any]] = []
    c_idx = 0
    for ref, lang, raw_t, norm_t in pages:
        if not norm_t.strip():
            continue
        start = 0
        n = len(norm_t)
        while start < n:
            end = min(n, start + chunk_chars)
            raw_slice = raw_t[start:end] if start < len(raw_t) else norm_t[start:end]
            norm_slice = norm_t[start:end]
            chunks.append(
                {
                    "page_or_sheet_ref": ref,
                    "chunk_index": c_idx,
                    "detected_language": lang,
                    "raw_content": raw_slice,
                    "normalized_content": norm_slice,
                }
            )
            c_idx += 1
            if end >= n:
                break
            start = max(0, end - overlap_chars)
    return chunks


def _deterministic_hash_embedding(text_val: str, dim: int = 1536) -> list[float]:
    """Deterministic unit-norm fallback vector when no external embedding key is set."""
    vec = [0.0] * dim
    tokens = re.findall(r"\w+", text_val.lower())
    if not tokens:
        return vec
    for tok in tokens:
        h = hashlib.sha256(tok.encode("utf-8")).digest()
        idx = int.from_bytes(h[:4], "big") % dim
        sign = 1.0 if (h[4] % 2 == 0) else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


def compute_embeddings(texts: list[str], settings: Settings | None = None) -> list[list[float]]:
    cfg = settings or get_settings()
    if not texts:
        return []
    emb_key = cfg.embedding_api_key or ("" if cfg.llm_provider.lower() == "groq" else cfg.llm_api_key)
    if not emb_key:
        return [_deterministic_hash_embedding(t, cfg.embedding_dim) for t in texts]

    from openai import OpenAI

    kwargs: dict[str, Any] = {"api_key": emb_key, "timeout": cfg.llm_timeout_seconds}
    base_url = cfg.embedding_base_url or cfg.llm_base_url
    if base_url and cfg.embedding_api_key:
        kwargs["base_url"] = base_url
    elif cfg.llm_base_url and not cfg.embedding_api_key:
        kwargs["base_url"] = cfg.llm_base_url
    try:
        client = OpenAI(**kwargs)
        resp = client.embeddings.create(model=cfg.embedding_model, input=[t[:8000] for t in texts])
        return [item.embedding for item in resp.data]
    except Exception:
        # Graceful fallback if configured LLM provider does not expose an embeddings endpoint
        return [_deterministic_hash_embedding(t, cfg.embedding_dim) for t in texts]


def _cosine_sim(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def hybrid_search_documents(
    db: Session,
    query: str,
    *,
    mode: str = "hybrid",
    language: str | None = None,
    category: str | None = None,
    supplier: str | None = None,
    needs_review: bool | None = None,
    invoice_number: str | None = None,
    date_from: str | date | None = None,
    date_to: str | date | None = None,
    min_amount: float | Decimal | None = None,
    max_amount: float | Decimal | None = None,
    include_historical: bool = False,
    limit: int = 10,
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """Active-version-authoritative hybrid search (FTS + pgvector RRF) with financial metadata filters."""
    q_norm = normalize_unicode_text(query, normalize_digits=True).strip()
    if not q_norm:
        return []

    stmt = select(DocumentChunk, Document).join(Document, DocumentChunk.document_id == Document.id)
    if not include_historical:
        stmt = stmt.where(DocumentChunk.version_id == Document.active_version_id)
    if language:
        stmt = stmt.where(Document.detected_language == language)
    if category:
        stmt = stmt.where(Document.category == category)
    has_fin_filter = any(
        v is not None and v != ""
        for v in (supplier, needs_review, invoice_number, date_from, date_to, min_amount, max_amount)
    )
    if has_fin_filter:
        subq = select(FinancialRecord.document_id)
        if not include_historical:
            subq = subq.join(Document, FinancialRecord.document_id == Document.id).where(
                FinancialRecord.version_id == Document.active_version_id
            )
        if supplier:
            subq = subq.where(FinancialRecord.supplier_name.ilike(f"%{supplier}%"))
        if needs_review is not None:
            subq = subq.where(FinancialRecord.needs_review == needs_review)
        if invoice_number:
            inv_q = invoice_number.strip()
            norm_q = re.sub(r"[^A-Za-z0-9]", "", inv_q).upper()
            if norm_q:
                subq = subq.where(
                    FinancialRecord.invoice_number.ilike(f"%{inv_q}%")
                    | FinancialRecord.normalized_invoice_number.ilike(f"%{norm_q}%")
                )
            else:
                subq = subq.where(FinancialRecord.invoice_number.ilike(f"%{inv_q}%"))
        if date_from:
            d_from = date_from if isinstance(date_from, date) else date.fromisoformat(str(date_from))
            subq = subq.where(FinancialRecord.invoice_date >= d_from)
        if date_to:
            d_to = date_to if isinstance(date_to, date) else date.fromisoformat(str(date_to))
            subq = subq.where(FinancialRecord.invoice_date <= d_to)
        if min_amount is not None:
            subq = subq.where(FinancialRecord.total >= Decimal(str(min_amount)))
        if max_amount is not None:
            subq = subq.where(FinancialRecord.total <= Decimal(str(max_amount)))
        stmt = stmt.where(Document.id.in_(subq))

    rows = db.execute(stmt).all()
    if not rows:
        return []

    # Keyword scoring
    q_tokens = [t for t in re.findall(r"\w+", q_norm.lower()) if len(t) >= 2]
    kw_ranked: list[tuple[float, Any, Any]] = []
    for chunk, doc in rows:
        content_low = chunk.normalized_content.lower()
        hits = sum(content_low.count(tok) for tok in q_tokens)
        if q_norm.lower() in content_low:
            hits += 5
        if hits > 0:
            kw_ranked.append((float(hits), chunk, doc))
    kw_ranked.sort(key=lambda x: x[0], reverse=True)

    # Semantic scoring
    q_emb = compute_embeddings([q_norm], settings=settings)[0]
    sem_ranked: list[tuple[float, Any, Any]] = []
    for chunk, doc in rows:
        if chunk.embedding:
            sim = _cosine_sim(q_emb, list(chunk.embedding))
            sem_ranked.append((sim, chunk, doc))
    sem_ranked.sort(key=lambda x: x[0], reverse=True)

    rrf_scores: dict[str, float] = {}
    meta: dict[str, dict[str, Any]] = {}

    if mode in {"keyword", "hybrid"}:
        for rank, (sc, chunk, doc) in enumerate(kw_ranked[: limit * 3]):
            rrf_scores[chunk.id] = rrf_scores.get(chunk.id, 0.0) + (1.0 / (60 + rank + 1))
            meta[chunk.id] = {
                "chunk_id": chunk.id,
                "document_id": doc.id,
                "version_id": chunk.version_id,
                "filename": doc.filename,
                "category": doc.category,
                "detected_language": chunk.detected_language,
                "page_or_sheet_ref": chunk.page_or_sheet_ref,
                "snippet": chunk.raw_content[:360],
                "keyword_score": round(sc, 4),
            }

    min_sem = 0.28 if (settings and (settings.embedding_api_key or (settings.llm_api_key and settings.llm_provider.lower() != "groq"))) else 0.20
    if mode in {"semantic", "hybrid"}:
        for rank, (sc, chunk, doc) in enumerate(sem_ranked[: limit * 3]):
            if sc < min_sem:
                continue
            rrf_scores[chunk.id] = rrf_scores.get(chunk.id, 0.0) + (1.0 / (60 + rank + 1))
            if chunk.id not in meta:
                meta[chunk.id] = {
                    "chunk_id": chunk.id,
                    "document_id": doc.id,
                    "version_id": chunk.version_id,
                    "filename": doc.filename,
                    "category": doc.category,
                    "detected_language": chunk.detected_language,
                    "page_or_sheet_ref": chunk.page_or_sheet_ref,
                    "snippet": chunk.raw_content[:360],
                    "keyword_score": 0.0,
                }
            meta[chunk.id]["semantic_score"] = round(sc, 4)

    ordered = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)[:limit]
    results = []
    for cid, score in ordered:
        entry = meta[cid]
        entry["score"] = round(score, 6)
        results.append(entry)
    return results


def answer_grounded_question(db: Session, question: str, settings: Settings | None = None) -> dict[str, Any]:
    """Evidence-grounded Q&A distinguishing EXPLICIT, CALCULATED (SQL), INTERPRETATION, and INSUFFICIENT_EVIDENCE."""
    q_low = question.lower()
    calculated_facts: list[dict[str, Any]] = []

    # Deterministic SQL path for aggregation / validation queries
    if any(k in q_low for k in ("total amount", "sum", "how many invoice", "count")):
        stmt = (
            select(
                func.count(FinancialRecord.id),
                func.coalesce(func.sum(FinancialRecord.total), 0),
                FinancialRecord.currency,
            )
            .join(Document, FinancialRecord.document_id == Document.id)
            .where(FinancialRecord.version_id == Document.active_version_id)
            .group_by(FinancialRecord.currency)
        )
        rows = db.execute(stmt).all()
        if rows:
            for cnt, total_sum, curr in rows:
                calculated_facts.append(
                    {
                        "type": "CALCULATED",
                        "statement": f"Active records ({curr or 'UNSPECIFIED'}): {cnt} financial records totaling {Decimal(str(total_sum)):.2f} {curr or ''}".strip(),
                    }
                )

    if any(k in q_low for k in ("inconsistent", "validation", "error", "mismatch", "review")):
        issue_rows = db.execute(
            select(FinancialRecord.invoice_number, Document.filename, ValidationIssue.rule_code, ValidationIssue.message)
            .join(Document, FinancialRecord.document_id == Document.id)
            .join(ValidationIssue, ValidationIssue.financial_record_id == FinancialRecord.id)
            .where(FinancialRecord.version_id == Document.active_version_id)
            .limit(15)
        ).all()
        for inv_no, fname, code, msg in issue_rows:
            calculated_facts.append(
                {
                    "type": "CALCULATED",
                    "statement": f"[{fname}] Invoice {inv_no or 'UNKNOWN'} -> {code}: {msg}",
                }
            )

    hits = hybrid_search_documents(db, question, mode="hybrid", limit=5, settings=settings)
    # Require meaningful keyword overlap or strong semantic similarity for grounded Q&A
    strong_hits = [
        h for h in hits if h.get("keyword_score", 0.0) >= 1.0 or h.get("semantic_score", 0.0) >= 0.30
    ]
    explicit_evidence = [
        {
            "type": "EXPLICIT_IN_DOCUMENT",
            "document_id": h["document_id"],
            "filename": h["filename"],
            "page_or_sheet_ref": h["page_or_sheet_ref"],
            "quote": h["snippet"],
        }
        for h in strong_hits
    ]

    if not explicit_evidence and not calculated_facts:
        return {
            "status": "INSUFFICIENT_EVIDENCE",
            "answer": "Insufficient evidence in indexed active documents to answer this question reliably.",
            "sections": [],
            "citations": [],
        }

    cfg = settings or get_settings()
    interpretation: str | None = None
    if cfg.llm_api_key and explicit_evidence:
        from openai import OpenAI

        kwargs: dict[str, Any] = {"api_key": cfg.llm_api_key, "timeout": cfg.llm_timeout_seconds}
        if cfg.llm_base_url:
            kwargs["base_url"] = cfg.llm_base_url
        client = OpenAI(**kwargs)
        context_block = "\n".join(
            f"- [{e['filename']} | {e['page_or_sheet_ref']}]: {e['quote']}" for e in explicit_evidence
        )
        calc_block = "\n".join(f"- {c['statement']}" for c in calculated_facts)
        resp = client.chat.completions.create(
            model=cfg.llm_model,
            temperature=0.0,
            messages=[
                {
                    "role": "system",
                    "content": "Answer strictly from the provided retrieved evidence and calculated SQL facts. Never invent facts not in evidence.",
                },
                {
                    "role": "user",
                    "content": f"Question: {question}\n\nCalculated Facts:\n{calc_block}\n\nEvidence:\n{context_block}",
                },
            ],
        )
        interpretation = resp.choices[0].message.content

    sections = calculated_facts + explicit_evidence
    if interpretation:
        sections.append({"type": "AI_INTERPRETATION", "statement": interpretation})

    summary_lines = [s["statement"] for s in calculated_facts]
    if interpretation:
        summary_lines.append(interpretation)
    elif explicit_evidence:
        summary_lines.append(f"Found {len(explicit_evidence)} relevant document evidence passages.")

    return {
        "status": "ANSWERED",
        "answer": "\n".join(summary_lines),
        "sections": sections,
        "citations": explicit_evidence,
    }
