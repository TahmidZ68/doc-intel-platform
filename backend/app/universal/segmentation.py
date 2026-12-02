from __future__ import annotations

import re
from rapidfuzz import fuzz

from app.schemas.universal import DocumentSegment, PageContent

_INV_NO_RE = re.compile(
    r"(?:invoice\s*(?:no|number|#)|inv\s*(?:no|#)|চালান\s*নং|رقم\s*الفاتورة|发票号)\s*[:#\-]?\s*([A-Za-z0-9\-/]{3,30})",
    re.IGNORECASE,
)
_PAGE_ONE_RE = re.compile(r"(?:\bpage\s*1\s*(?:of|/)\s*\d+|\b1\s*/\s*\d+\b|পৃষ্ঠা\s*[১1]|صفحة\s*[١1])", re.IGNORECASE)
_CONT_PAGE_RE = re.compile(r"(?:\bpage\s*[2-9]\d*\s*(?:of|/)|\bcontinued\b)", re.IGNORECASE)


def _top_header_text(page: PageContent) -> str:
    lines = [ln.strip() for ln in page.normalized_text.splitlines() if ln.strip()]
    return " ".join(lines[:6])[:300]


def _extract_invoice_token(text: str) -> str | None:
    m = _INV_NO_RE.search(text[:1500])
    return m.group(1).strip().upper() if m else None


def score_page_boundary(prev_page: PageContent, curr_page: PageContent) -> tuple[float, list[str]]:
    """Provisional heuristic multi-signal boundary scorer (calibrated empirically later)."""
    score = 0.0
    signals: list[str] = []

    prev_inv = _extract_invoice_token(prev_page.normalized_text)
    curr_inv = _extract_invoice_token(curr_page.normalized_text)
    if prev_inv and curr_inv and prev_inv != curr_inv:
        score += 0.45
        signals.append(f"invoice_id_changed:{prev_inv}->{curr_inv}")

    curr_head = _top_header_text(curr_page)
    prev_head = _top_header_text(prev_page)

    if _PAGE_ONE_RE.search(curr_page.normalized_text[:600]) or _PAGE_ONE_RE.search(curr_page.normalized_text[-300:]):
        score += 0.35
        signals.append("page_numbering_reset")
    elif _CONT_PAGE_RE.search(curr_page.normalized_text[:600]):
        score -= 0.30
        signals.append("explicit_continuation_marker")

    if prev_head and curr_head:
        sim = fuzz.token_set_ratio(prev_head, curr_head)
        if sim < 45:
            score += 0.25
            signals.append(f"header_shift_sim_{sim}")
        elif sim > 85 and not (prev_inv and curr_inv and prev_inv != curr_inv):
            score -= 0.15
            signals.append(f"header_consistent_sim_{sim}")

    # Layout fingerprint shift (number of top-zone blocks)
    if prev_page.layout_blocks and curr_page.layout_blocks:
        prev_top_y = min(b["bbox"]["y0"] for b in prev_page.layout_blocks)
        curr_top_y = min(b["bbox"]["y0"] for b in curr_page.layout_blocks)
        if abs(prev_top_y - curr_top_y) > 0.15:
            score += 0.10
            signals.append("top_layout_offset_shift")

    return max(0.0, min(1.0, round(score, 3))), signals


def segment_pages(pages: list[PageContent]) -> list[DocumentSegment]:
    """Group consecutive pages into segments; flag ambiguous boundaries rather than silently splitting."""
    if not pages:
        return []
    if len(pages) == 1:
        p = pages[0]
        return [
            DocumentSegment(
                segment_ref=p.page_or_sheet_ref,
                page_indices=[p.page_index],
                page_refs=[p.page_or_sheet_ref],
                boundary_confidence=1.0,
                boundary_status="CLEAR",
                boundary_signals=[],
                raw_text=p.raw_text,
                normalized_text=p.normalized_text,
            )
        ]

    segments: list[DocumentSegment] = []
    current_group: list[PageContent] = [pages[0]]
    group_status = "CLEAR"
    group_conf = 1.0
    group_signals: list[str] = []

    for curr in pages[1:]:
        prev = current_group[-1]
        b_score, signals = score_page_boundary(prev, curr)

        if b_score >= 0.65:
            # High-confidence new document boundary
            segments.append(_build_segment(current_group, group_conf, group_status, group_signals))
            current_group = [curr]
            group_status = "CLEAR"
            group_conf = b_score
            group_signals = signals
        elif 0.35 <= b_score < 0.65:
            # Uncertain boundary: keep contiguous & preserve flag for human review
            current_group.append(curr)
            group_status = "AMBIGUOUS_SEGMENT_BOUNDARY"
            group_conf = b_score
            group_signals.extend([f"p{curr.page_index + 1}:{s}" for s in signals])
        else:
            current_group.append(curr)

    segments.append(_build_segment(current_group, group_conf, group_status, group_signals))
    return segments


def _build_segment(
    group: list[PageContent],
    boundary_conf: float,
    boundary_status: str,
    signals: list[str],
) -> DocumentSegment:
    first_ref = group[0].page_or_sheet_ref
    last_ref = group[-1].page_or_sheet_ref
    seg_ref = first_ref if len(group) == 1 else f"{first_ref}_to_{last_ref}"
    return DocumentSegment(
        segment_ref=seg_ref,
        page_indices=[p.page_index for p in group],
        page_refs=[p.page_or_sheet_ref for p in group],
        boundary_confidence=boundary_conf,
        boundary_status=boundary_status,
        boundary_signals=signals,
        raw_text="\n\n".join(p.raw_text for p in group if p.raw_text),
        normalized_text="\n\n".join(p.normalized_text for p in group if p.normalized_text),
    )
