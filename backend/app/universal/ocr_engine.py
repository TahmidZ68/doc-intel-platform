from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageSequence

from app.config import get_settings

Image.MAX_IMAGE_PIXELS = get_settings().max_image_pixels


@dataclass
class OCRResult:
    raw_text: str
    confidence: float | None
    engine: str
    blocks: list[dict[str, Any]]
    status: str = "COMPLETED"
    error_message: str | None = None


@dataclass
class OCRCapabilities:
    tesseract_installed: bool
    tesseract_languages: list[str]
    rapidocr_available: bool
    rapidocr_supported_scripts: list[str]
    language_routes: dict[str, dict[str, Any]]


@lru_cache
def _get_rapidocr():
    try:
        from rapidocr_onnxruntime import RapidOCR

        return RapidOCR()
    except Exception:
        return None


def probe_ocr_capabilities() -> OCRCapabilities:
    """Inspect actual runtime OCR binaries, Tesseract language packs, and RapidOCR weights."""
    tesseract_bin = shutil.which("tesseract")
    tess_langs: list[str] = []
    tess_ok = False
    if tesseract_bin:
        try:
            proc = subprocess.run(
                [tesseract_bin, "--list-langs"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.returncode == 0:
                tess_ok = True
                for line in proc.stdout.splitlines()[1:]:
                    lang = line.strip()
                    if lang:
                        tess_langs.append(lang)
        except Exception:
            tess_ok = False

    rapid_ok = _get_rapidocr() is not None
    # RapidOCR default PP-OCRv4 models support Latin/English and Simplified Chinese reliably;
    # Bengali and Arabic are routed to Tesseract where trained packs exist.
    rapid_scripts = ["LATIN", "CJK"] if rapid_ok else []

    def _route_info(lang_code: str, tess_pack: str, allow_rapid: bool) -> dict[str, Any]:
        engines: list[str] = []
        if allow_rapid and rapid_ok:
            engines.append("rapidocr")
        if tess_ok and tess_pack in tess_langs:
            engines.append(f"tesseract:{tess_pack}")
        return {
            "language_detection": "supported",
            "available": len(engines) > 0,
            "engines": engines,
            "status": "runtime_verified" if engines else "OCR_LANGUAGE_PACK_UNAVAILABLE",
        }

    routes = {
        "en": _route_info("en", "eng", allow_rapid=True),
        "bn": _route_info("bn", "ben", allow_rapid=False),
        "ar": _route_info("ar", "ara", allow_rapid=False),
        "zh": _route_info("zh", "chi_sim", allow_rapid=True),
    }

    return OCRCapabilities(
        tesseract_installed=tess_ok,
        tesseract_languages=sorted(tess_langs),
        rapidocr_available=rapid_ok,
        rapidocr_supported_scripts=rapid_scripts,
        language_routes=routes,
    )


def preprocess_image_for_ocr(img_bgr: np.ndarray) -> tuple[np.ndarray, bool]:
    """Apply conditional preprocessing (upscale, deskew, contrast enhancement) when quality is low."""
    h, w = img_bgr.shape[:2]
    preprocessed = False

    # Upscale small scans to improve character recognition
    if min(h, w) < 900:
        scale = min(2.0, 1200.0 / max(min(h, w), 1))
        img_bgr = cv2.resize(img_bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        preprocessed = True

    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)

    # Check true dynamic range (p95 - p5); enhance only genuinely washed-out/noisy scans
    p5, p95 = float(np.percentile(gray, 5)), float(np.percentile(gray, 95))
    lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    if (p95 - p5) < 100.0:
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        gray = clahe.apply(gray)
        preprocessed = True
    if lap_var < 60.0:
        gray = cv2.bilateralFilter(gray, 5, 35, 35)
        preprocessed = True

    # Mild deskew estimation using foreground pixel orientation
    coords = np.column_stack(np.where(gray < 200))
    if len(coords) > 200:
        angle = cv2.minAreaRect(coords)[-1]
        if angle < -45:
            angle = -(90 + angle)
        else:
            angle = -angle
        if 1.0 < abs(angle) < 15.0:
            (ch, cw) = gray.shape[:2]
            center = (cw // 2, ch // 2)
            m = cv2.getRotationMatrix2D(center, angle, 1.0)
            gray = cv2.warpAffine(gray, m, (cw, ch), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
            preprocessed = True

    out_bgr = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    return out_bgr, preprocessed


def _run_rapidocr(img_bgr: np.ndarray) -> OCRResult:
    engine = _get_rapidocr()
    if engine is None:
        return OCRResult(
            raw_text="",
            confidence=None,
            engine="rapidocr",
            blocks=[],
            status="FAILED",
            error_message="RapidOCR engine is not available.",
        )

    h, w = img_bgr.shape[:2]
    result, _ = engine(img_bgr)
    if not result:
        return OCRResult(raw_text="", confidence=0.0, engine="rapidocr", blocks=[], status="COMPLETED")

    lines: list[str] = []
    confs: list[float] = []
    blocks: list[dict[str, Any]] = []

    for item in result:
        box, text_val, conf = item[0], str(item[1]), float(item[2])
        lines.append(text_val)
        confs.append(conf)
        xs = [pt[0] for pt in box]
        ys = [pt[1] for pt in box]
        blocks.append(
            {
                "text": text_val,
                "confidence": round(conf, 4),
                "bbox": {
                    "x0": round(max(0.0, min(xs) / max(w, 1)), 4),
                    "y0": round(max(0.0, min(ys) / max(h, 1)), 4),
                    "x1": round(min(1.0, max(xs) / max(w, 1)), 4),
                    "y1": round(min(1.0, max(ys) / max(h, 1)), 4),
                },
            }
        )

    mean_conf = round(sum(confs) / len(confs), 4) if confs else 0.0
    return OCRResult(
        raw_text="\n".join(lines),
        confidence=mean_conf,
        engine="rapidocr",
        blocks=blocks,
        status="COMPLETED",
    )


def _run_tesseract(img_bgr: np.ndarray, lang_pack: str) -> OCRResult:
    caps = probe_ocr_capabilities()
    if not caps.tesseract_installed:
        return OCRResult(
            raw_text="",
            confidence=None,
            engine=f"tesseract:{lang_pack}",
            blocks=[],
            status="FAILED",
            error_message="OCR_ENGINE_UNAVAILABLE: Tesseract binary not installed.",
        )

    required = [p for p in lang_pack.split("+") if p]
    missing = [p for p in required if p not in caps.tesseract_languages]
    if missing:
        return OCRResult(
            raw_text="",
            confidence=None,
            engine=f"tesseract:{lang_pack}",
            blocks=[],
            status="FAILED",
            error_message=f"OCR_LANGUAGE_PACK_UNAVAILABLE: missing {missing}",
        )

    import pytesseract

    h, w = img_bgr.shape[:2]
    rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
    data = pytesseract.image_to_data(rgb, lang=lang_pack, output_type=pytesseract.Output.DICT, timeout=45)
    lines_grouped: dict[tuple[int, int, int], list[str]] = {}
    confs: list[float] = []
    blocks: list[dict[str, Any]] = []
    n = len(data.get("text", []))
    for i in range(n):
        txt = (data["text"][i] or "").strip()
        if not txt:
            continue
        conf_raw = float(data["conf"][i])
        conf = max(0.0, min(1.0, conf_raw / 100.0)) if conf_raw >= 0 else 0.0
        key = (
            int(data.get("block_num", [0] * n)[i]),
            int(data.get("par_num", [0] * n)[i]),
            int(data.get("line_num", [0] * n)[i]),
        )
        lines_grouped.setdefault(key, []).append(txt)
        confs.append(conf)
        x, y, bw, bh = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
        blocks.append(
            {
                "text": txt,
                "confidence": round(conf, 4),
                "bbox": {
                    "x0": round(x / max(w, 1), 4),
                    "y0": round(y / max(h, 1), 4),
                    "x1": round(min(1.0, (x + bw) / max(w, 1)), 4),
                    "y1": round(min(1.0, (y + bh) / max(h, 1)), 4),
                },
            }
        )

    raw_text = "\n".join(" ".join(words) for words in lines_grouped.values()).strip()
    mean_conf = round(sum(confs) / len(confs), 4) if confs else 0.0
    return OCRResult(
        raw_text=raw_text,
        confidence=mean_conf,
        engine=f"tesseract:{lang_pack}",
        blocks=blocks,
        status="COMPLETED",
    )


def _looks_clean_latin_or_cjk(text: str, conf: float | None) -> bool:
    """Detect whether RapidOCR output is high-confidence clean text vs. misread non-Latin script."""
    if not text or (conf or 0.0) < 0.90:
        return False
    # Non-ASCII Latin diacritic characters frequently appear when RapidOCR misreads Arabic/Bengali glyphs
    weird_latin = sum(1 for ch in text if 0x00C0 <= ord(ch) <= 0x024F)
    cjk_chars = sum(1 for ch in text if 0x4E00 <= ord(ch) <= 0x9FFF)
    if weird_latin >= 2 and cjk_chars == 0:
        return False
    return True


def _detect_osd_script(img_bgr: np.ndarray) -> str | None:
    try:
        import pytesseract

        rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
        osd = pytesseract.image_to_osd(rgb, output_type=pytesseract.Output.DICT, timeout=10)
        return osd.get("script")
    except Exception:
        return None


def run_ocr_on_bgr(img_bgr: np.ndarray, language_hint: str | None = None) -> tuple[OCRResult, bool]:
    """Route OCR cleanly based on verified capabilities, language hint, or OSD/probe fallback."""
    proc_img, was_preprocessed = preprocess_image_for_ocr(img_bgr)
    if language_hint:
        hint = language_hint.lower()
        if hint in {"bn", "ben"}:
            return _run_tesseract(proc_img, "ben+eng"), was_preprocessed
        if hint in {"ar", "ara"}:
            return _run_tesseract(proc_img, "ara+eng"), was_preprocessed
        if hint in {"zh", "chi_sim"}:
            res = _run_rapidocr(proc_img)
            if res.status == "COMPLETED" and res.raw_text.strip():
                return res, was_preprocessed
            return _run_tesseract(proc_img, "chi_sim+eng"), was_preprocessed

    # Primary: RapidOCR (fast & accurate for clean Latin and CJK)
    rapid_res = _run_rapidocr(proc_img)
    if rapid_res.status == "COMPLETED" and _looks_clean_latin_or_cjk(rapid_res.raw_text, rapid_res.confidence) and len(rapid_res.raw_text.strip()) >= 20:
        return rapid_res, was_preprocessed

    # When RapidOCR is absent, low-confidence, or emits suspicious non-ASCII Latin fragments,
    # check Tesseract OSD script detection first before choosing an engine.
    caps = probe_ocr_capabilities()
    if caps.tesseract_installed and "osd" in caps.tesseract_languages:
        osd_script = _detect_osd_script(proc_img)
        if osd_script == "Arabic" and "ara" in caps.tesseract_languages:
            return _run_tesseract(proc_img, "ara+eng"), was_preprocessed
        if osd_script == "Bengali" and "ben" in caps.tesseract_languages:
            return _run_tesseract(proc_img, "ben+eng"), was_preprocessed

    # Fallback probe across installed Tesseract packs
    candidates: list[OCRResult] = [rapid_res] if rapid_res.status == "COMPLETED" else []
    for pack in ("eng", "ben+eng", "ara+eng"):
        needed = pack.split("+")
        if caps.tesseract_installed and all(p in caps.tesseract_languages for p in needed):
            cand = _run_tesseract(proc_img, pack)
            if cand.status == "COMPLETED" and cand.raw_text.strip():
                candidates.append(cand)

    if not candidates:
        return rapid_res, was_preprocessed

    def _score(r: OCRResult) -> float:
        conf = r.confidence or 0.0
        txt = r.raw_text.strip()
        if not txt:
            return 0.0
        non_latin = sum(1 for ch in txt if (0x0980 <= ord(ch) <= 0x09FF) or (0x0600 <= ord(ch) <= 0x06FF))
        script_bonus = 0.25 if (non_latin >= 5 and ("ben" in r.engine or "ara" in r.engine)) else 0.0
        return conf + script_bonus

    best = max(candidates, key=_score)
    return best, was_preprocessed


def extract_image_frames_bgr(file_path: str) -> list[np.ndarray]:
    """Load single image or all frames of a multi-page TIFF safely."""
    frames: list[np.ndarray] = []
    with Image.open(file_path) as im:
        for frame in ImageSequence.Iterator(im):
            rgb = frame.convert("RGB")
            arr = np.array(rgb)
            bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
            frames.append(bgr)
    return frames
