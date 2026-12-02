from __future__ import annotations

import re

from app.schemas.common import DocumentCategory
from app.schemas.universal import ClassificationOutput

_CATEGORY_KEYWORDS: dict[DocumentCategory, list[tuple[str, float]]] = {
    DocumentCategory.INVOICE: [
        (r"\binvoice\b", 0.45), (r"\btax\s+invoice\b", 0.55), (r"\binvoice\s*(?:no|number|#)\b", 0.45),
        (r"\bbill\s*to\b", 0.25), (r"\bsubtotal\b", 0.20), (r"\bamount\s*due\b", 0.25),
        (r"চালান", 0.50), (r"فاتورة", 0.50), (r"发票", 0.50),
    ],
    DocumentCategory.RECEIPT: [
        (r"\breceipt\b", 0.50), (r"\bpos\b", 0.20), (r"\bpaid\s+in\s+full\b", 0.25),
        (r"\bcashier\b", 0.25), (r"\bchange\s+due\b", 0.25), (r"রসিদ", 0.50), (r"إيصال", 0.50), (r"收据", 0.50),
    ],
    DocumentCategory.PURCHASE_ORDER: [
        (r"\bpurchase\s+order\b", 0.60), (r"\bp\.?o\.?\s*(?:no|number|#)\b", 0.45), (r"\bship\s*to\b", 0.20),
    ],
    DocumentCategory.STATEMENT: [
        (r"\baccount\s+statement\b", 0.60), (r"\bstatement\s+of\s+account\b", 0.60), (r"\bopening\s+balance\b", 0.35),
    ],
    DocumentCategory.CONTRACT: [
        (r"\bagreement\b", 0.40), (r"\bhereby\s+agrees?\b", 0.45), (r"\bterms\s+and\s+conditions\b", 0.30),
        (r"\bwitnesseth\b", 0.45), (r"\bgoverning\s+law\b", 0.35),
    ],
    DocumentCategory.BUSINESS_REPORT: [
        (r"\bexecutive\s+summary\b", 0.45), (r"\bquarterly\s+report\b", 0.50), (r"\bannual\s+report\b", 0.50),
    ],
    DocumentCategory.FORM: [
        (r"\bapplication\s+form\b", 0.45), (r"\bsignature\s+of\s+applicant\b", 0.40),
    ],
}


def classify_document_text(text: str, file_ext: str = "pdf") -> ClassificationOutput:
    sample = (text or "")[:6000]
    if not sample.strip():
        return ClassificationOutput(
            category=DocumentCategory.UNKNOWN,
            confidence_heuristic=0.0,
            classifier_source="RULE",
            rationale="Empty text; unable to classify.",
        )

    scores: dict[DocumentCategory, float] = {}
    matched_terms: dict[DocumentCategory, list[str]] = {}
    for cat, patterns in _CATEGORY_KEYWORDS.items():
        cat_score = 0.0
        hits: list[str] = []
        for pat, weight in patterns:
            if re.search(pat, sample, re.IGNORECASE):
                cat_score += weight
                hits.append(pat)
        if cat_score > 0:
            scores[cat] = min(0.99, round(cat_score, 3))
            matched_terms[cat] = hits

    if not scores:
        if file_ext in {"xlsx", "xls", "csv"}:
            return ClassificationOutput(
                category=DocumentCategory.INVOICE,
                confidence_heuristic=0.45,
                classifier_source="RULE",
                rationale="Tabular financial spreadsheet default heuristic.",
            )
        return ClassificationOutput(
            category=DocumentCategory.OTHER,
            confidence_heuristic=0.35,
            classifier_source="RULE",
            rationale="No specific category keywords matched.",
        )

    best_cat = max(scores, key=lambda c: scores[c])
    best_score = scores[best_cat]
    return ClassificationOutput(
        category=best_cat,
        confidence_heuristic=best_score,
        classifier_source="RULE",
        rationale=f"Matched {len(matched_terms[best_cat])} rule patterns for {best_cat.value}.",
    )
