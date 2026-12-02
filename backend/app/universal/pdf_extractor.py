from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from typing import Any

import cv2
import pymupdf as fitz
import numpy as np

from app.config import get_settings
from app.schemas.universal import PageContent
from app.universal.language import detect_script_and_language, normalize_unicode_text
from app.universal.ocr_engine import extract_image_frames_bgr, run_ocr_on_bgr


class PDFExtractionError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


def _is_garbled_text(text: str) -> bool:
    if not text:
        return True
    alnum_or_alpha = sum(1 for c in text if c.isalnum())
    if alnum_or_alpha < 35:
        return True
    replacement_chars = text.count("\ufffd")
    return (replacement_chars / max(len(text), 1)) > 0.05


def _extract_digital_blocks(page: fitz.Page) -> list[dict[str, Any]]:
    rect = page.rect
    pw = max(rect.width, 1.0)
    ph = max(rect.height, 1.0)
    blocks_out: list[dict[str, Any]] = []
    for blk in page.get_text("blocks"):
        x0, y0, x1, y1, txt, *_ = blk
        clean = (txt or "").strip()
        if not clean:
            continue
        blocks_out.append(
            {
                "text": clean,
                "bbox": {
                    "x0": round(max(0.0, x0 / pw), 4),
                    "y0": round(max(0.0, y0 / ph), 4),
                    "x1": round(min(1.0, x1 / pw), 4),
                    "y1": round(min(1.0, y1 / ph), 4),
                },
            }
        )
    return blocks_out


def stream_pdf_pages(
    file_path: Path,
    start_page: int = 0,
    end_page: int | None = None,
    language_hint: str | None = None,
    dpi: int = 200,
) -> Generator[PageContent, None, None]:
    """Stream PDF pages lazily so 1,000-page PDFs stay within bounded memory."""
    settings = get_settings()
    try:
        doc = fitz.open(str(file_path))
    except Exception as exc:
        raise PDFExtractionError("CORRUPT_PDF", f"Unable to open PDF document: {exc}") from exc
    try:
        if getattr(doc, "is_encrypted", False) or getattr(doc, "needs_pass", False):
            raise PDFExtractionError(
                "ENCRYPTED_PDF_UNSUPPORTED",
                "Password-protected or encrypted PDF documents are not supported.",
            )
        total_pages = len(doc)
        if total_pages == 0:
            raise PDFExtractionError("EMPTY_PDF", "PDF document contains zero pages.")
        if total_pages > settings.max_pdf_pages:
            raise PDFExtractionError(
                "PDF_PAGE_LIMIT_EXCEEDED",
                f"PDF page count {total_pages} exceeds max limit {settings.max_pdf_pages}",
            )

        stop = min(total_pages, end_page) if end_page is not None else total_pages
        for idx in range(start_page, stop):
            try:
                page = doc.load_page(idx)
                raw_digital = page.get_text("text") or ""
                if not _is_garbled_text(raw_digital):
                    blocks = _extract_digital_blocks(page)
                    norm_text = normalize_unicode_text(raw_digital)
                    lang_res = detect_script_and_language(norm_text)
                    yield PageContent(
                        page_index=idx,
                        page_or_sheet_ref=f"page_{idx + 1}",
                        extraction_route="DIGITAL",
                        ocr_engine=None,
                        ocr_confidence=1.0,
                        detected_script=lang_res.detected_script,
                        detected_language=lang_res.detected_language,
                        language_confidence=lang_res.language_confidence,
                        raw_text=raw_digital,
                        normalized_text=norm_text,
                        layout_blocks=blocks,
                        status="COMPLETED",
                    )
                    continue

                # Route to OCR via single-page rasterization and immediate bitmap release
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                img_bgr = cv2.cvtColor(img, cv2.COLOR_RGB2BGR) if pix.n == 3 else cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
                del pix  # Release C pixmap buffer immediately

                ocr_res, preprocessed = run_ocr_on_bgr(img_bgr, language_hint=language_hint)
                # Retry at higher DPI once if OCR confidence is very low
                if ocr_res.status == "COMPLETED" and (ocr_res.confidence or 0.0) < 0.60 and dpi < 280:
                    pix_hi = page.get_pixmap(dpi=300, alpha=False)
                    img_hi = np.frombuffer(pix_hi.samples, dtype=np.uint8).reshape(pix_hi.height, pix_hi.width, pix_hi.n)
                    img_hi_bgr = cv2.cvtColor(img_hi, cv2.COLOR_RGB2BGR)
                    del pix_hi
                    ocr_hi, prep_hi = run_ocr_on_bgr(img_hi_bgr, language_hint=language_hint)
                    if (ocr_hi.confidence or 0.0) > (ocr_res.confidence or 0.0):
                        ocr_res, preprocessed = ocr_hi, prep_hi

                norm_text = normalize_unicode_text(ocr_res.raw_text)
                lang_res = detect_script_and_language(norm_text)
                route = "PREPROCESS_OCR" if preprocessed else (
                    "OCR_TESSERACT" if ocr_res.engine.startswith("tesseract") else "OCR_RAPIDOCR"
                )
                yield PageContent(
                    page_index=idx,
                    page_or_sheet_ref=f"page_{idx + 1}",
                    extraction_route=route,
                    ocr_engine=ocr_res.engine,
                    ocr_confidence=ocr_res.confidence,
                    detected_script=lang_res.detected_script,
                    detected_language=lang_res.detected_language,
                    language_confidence=lang_res.language_confidence,
                    raw_text=ocr_res.raw_text,
                    normalized_text=norm_text,
                    layout_blocks=ocr_res.blocks,
                    status=ocr_res.status,
                    error_message=ocr_res.error_message,
                )
            except Exception as exc:
                yield PageContent(
                    page_index=idx,
                    page_or_sheet_ref=f"page_{idx + 1}",
                    extraction_route="FAILED",
                    status="FAILED",
                    error_message=str(exc),
                )
    finally:
        doc.close()


def get_pdf_page_count(file_path: Path) -> int:
    try:
        with fitz.open(str(file_path)) as doc:
            if getattr(doc, "is_encrypted", False) or getattr(doc, "needs_pass", False):
                raise PDFExtractionError(
                    "ENCRYPTED_PDF_UNSUPPORTED",
                    "Password-protected or encrypted PDF documents are not supported.",
                )
            total = len(doc)
            if total == 0:
                raise PDFExtractionError("EMPTY_PDF", "PDF document contains zero pages.")
            return total
    except PDFExtractionError:
        raise
    except Exception as exc:
        raise PDFExtractionError("CORRUPT_PDF", f"Unable to inspect PDF document: {exc}") from exc


def extract_image_file_pages(file_path: Path, language_hint: str | None = None) -> list[PageContent]:
    frames = extract_image_frames_bgr(str(file_path))
    pages: list[PageContent] = []
    for idx, frame in enumerate(frames):
        ocr_res, preprocessed = run_ocr_on_bgr(frame, language_hint=language_hint)
        norm_text = normalize_unicode_text(ocr_res.raw_text)
        lang_res = detect_script_and_language(norm_text)
        route = "PREPROCESS_OCR" if preprocessed else (
            "OCR_TESSERACT" if ocr_res.engine.startswith("tesseract") else "OCR_RAPIDOCR"
        )
        pages.append(
            PageContent(
                page_index=idx,
                page_or_sheet_ref=f"frame_{idx + 1}" if len(frames) > 1 else "page_1",
                extraction_route=route,
                ocr_engine=ocr_res.engine,
                ocr_confidence=ocr_res.confidence,
                detected_script=lang_res.detected_script,
                detected_language=lang_res.detected_language,
                language_confidence=lang_res.language_confidence,
                raw_text=ocr_res.raw_text,
                normalized_text=norm_text,
                layout_blocks=ocr_res.blocks,
                status=ocr_res.status,
                error_message=ocr_res.error_message,
            )
        )
    return pages
