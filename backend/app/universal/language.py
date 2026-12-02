from __future__ import annotations

import re
import unicodedata
from langdetect import DetectorFactory, LangDetectException, detect_langs

from app.schemas.common import ScriptType
from app.schemas.universal import LanguageDetectionResult

DetectorFactory.seed = 42

_DIGIT_TRANSLATION = str.maketrans(
    {
        # Bengali digits
        "০": "0", "১": "1", "২": "2", "৩": "3", "৪": "4",
        "৫": "5", "৬": "6", "৭": "7", "৮": "8", "৯": "9",
        # Arabic-Indic digits
        "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4",
        "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9",
        # Eastern Arabic-Indic (Persian/Urdu)
        "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4",
        "۵": "5", "۶": "6", "۷": "7", "۸": "8", "۹": "9",
    }
)


_BIDI_MARKS_RE = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def normalize_unicode_text(raw_text: str, normalize_digits: bool = False) -> str:
    """Normalize raw text via Unicode NFC (stripping invisible bidi format marks) without mutating raw_text."""
    nfc = _BIDI_MARKS_RE.sub("", unicodedata.normalize("NFC", raw_text))
    if normalize_digits:
        nfc = nfc.translate(_DIGIT_TRANSLATION)
    # Collapse erratic horizontal spaces while keeping line breaks intact
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in nfc.splitlines()]
    return "\n".join(lines).strip()


def normalize_digits_only(text: str) -> str:
    return unicodedata.normalize("NFC", text).translate(_DIGIT_TRANSLATION)


def detect_script_and_language(text: str) -> LanguageDetectionResult:
    """Distinguish detected_script (Unicode block) from detected_language."""
    sample = (text or "").strip()
    if len(sample) < 3:
        return LanguageDetectionResult(
            detected_script=ScriptType.UNKNOWN,
            primary_script=ScriptType.UNKNOWN,
            secondary_scripts=[],
            detected_language="unknown",
            language_confidence=None,
            script_ratios={},
        )

    counts = {"LATIN": 0, "BENGALI": 0, "ARABIC": 0, "CJK": 0}
    has_kana = False
    has_hangul = False
    total_alpha = 0
    for ch in sample:
        cp = ord(ch)
        if 0x0980 <= cp <= 0x09FF:
            counts["BENGALI"] += 1
            total_alpha += 1
        elif 0x0600 <= cp <= 0x06FF or 0x0750 <= cp <= 0x077F:
            counts["ARABIC"] += 1
            total_alpha += 1
        elif 0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF:
            counts["CJK"] += 1
            total_alpha += 1
        elif (0x3040 <= cp <= 0x30FF):
            has_kana = True
            counts["CJK"] += 1
            total_alpha += 1
        elif (0xAC00 <= cp <= 0xD7AF) or (0x1100 <= cp <= 0x11FF):
            has_hangul = True
            counts["CJK"] += 1
            total_alpha += 1
        elif ("A" <= ch <= "Z") or ("a" <= ch <= "z") or (0x00C0 <= cp <= 0x024F):
            counts["LATIN"] += 1
            total_alpha += 1

    if total_alpha == 0:
        return LanguageDetectionResult(
            detected_script=ScriptType.UNKNOWN,
            primary_script=ScriptType.UNKNOWN,
            secondary_scripts=[],
            detected_language="unknown",
            language_confidence=None,
            script_ratios={},
        )

    ratios = {k: round(v / total_alpha, 4) for k, v in counts.items() if v > 0}
    sorted_scripts = sorted(ratios.items(), key=lambda kv: kv[1], reverse=True)
    top_script, top_ratio = sorted_scripts[0]
    primary_script = ScriptType(top_script)
    secondary_scripts = [k for k, r in sorted_scripts[1:] if r >= 0.05]

    # Classify MIXED only when truly balanced across scripts; preserve primary script when >= 65%
    if len(sorted_scripts) > 1 and top_ratio < 0.65 and sorted_scripts[1][1] >= 0.35:
        detected_script = ScriptType.MIXED
    else:
        detected_script = primary_script

    # Very short text: do not force a language guess
    if total_alpha < 12:
        default_lang = {"BENGALI": "bn", "ARABIC": "ar", "CJK": "zh"}.get(top_script, "unknown")
        if detected_script == ScriptType.MIXED:
            default_lang = "mixed"
        return LanguageDetectionResult(
            detected_script=detected_script,
            primary_script=primary_script,
            secondary_scripts=secondary_scripts,
            detected_language=default_lang if top_ratio > 0.7 else "unknown",
            language_confidence=None,
            script_ratios=ratios,
        )

    if detected_script == ScriptType.MIXED:
        return LanguageDetectionResult(
            detected_script=ScriptType.MIXED,
            primary_script=primary_script,
            secondary_scripts=secondary_scripts,
            detected_language="mixed",
            language_confidence=round(top_ratio, 3),
            script_ratios=ratios,
        )

    if primary_script == ScriptType.BENGALI:
        return LanguageDetectionResult(
            detected_script=detected_script,
            primary_script=primary_script,
            secondary_scripts=secondary_scripts,
            detected_language="bn",
            language_confidence=round(top_ratio, 3),
            script_ratios=ratios,
        )

    if primary_script == ScriptType.CJK:
        if has_hangul and not has_kana:
            cjk_lang = "ko"
        elif has_kana:
            cjk_lang = "ja"
        else:
            cjk_lang = "zh"
        return LanguageDetectionResult(
            detected_script=detected_script,
            primary_script=primary_script,
            secondary_scripts=secondary_scripts,
            detected_language=cjk_lang,
            language_confidence=round(top_ratio, 3),
            script_ratios=ratios,
        )

    if primary_script == ScriptType.ARABIC:
        return LanguageDetectionResult(
            detected_script=detected_script,
            primary_script=primary_script,
            secondary_scripts=secondary_scripts,
            detected_language="ar",
            language_confidence=round(top_ratio, 3),
            script_ratios=ratios,
        )

    # Use langdetect for Latin disambiguation (e.g., en vs fr/de)
    try:
        preds = detect_langs(sample[:2000])
        if preds:
            lang = preds[0].lang
            if lang.startswith("zh"):
                lang = "zh"
            conf = round(float(preds[0].prob), 3)
            if conf < 0.55:
                return LanguageDetectionResult(
                    detected_script=detected_script,
                    primary_script=primary_script,
                    secondary_scripts=secondary_scripts,
                    detected_language="unknown",
                    language_confidence=conf,
                    script_ratios=ratios,
                )
            return LanguageDetectionResult(
                detected_script=detected_script,
                primary_script=primary_script,
                secondary_scripts=secondary_scripts,
                detected_language=lang,
                language_confidence=conf,
                script_ratios=ratios,
            )
    except LangDetectException:
        pass

    fallback_lang = {"LATIN": "en", "ARABIC": "ar", "CJK": "zh"}.get(top_script, "unknown")
    return LanguageDetectionResult(
        detected_script=detected_script,
        primary_script=primary_script,
        secondary_scripts=secondary_scripts,
        detected_language=fallback_lang,
        language_confidence=None,
        script_ratios=ratios,
    )
