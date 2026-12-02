from __future__ import annotations

import unicodedata

from app.schemas.common import ScriptType
from app.universal.language import (
    detect_script_and_language,
    normalize_digits_only,
    normalize_unicode_text,
)


def test_script_and_language_separation():
    en = detect_script_and_language("Invoice #1042 from Acme Corporation, Total USD 500.00")
    assert en.detected_script == ScriptType.LATIN
    assert en.detected_language == "en"

    bn = detect_script_and_language("চালান নং ১০৪২ সরবরাহকারী রহিম এন্টারপ্রাইজ মোট ১২৫০ টাকা")
    assert bn.detected_script == ScriptType.BENGALI
    assert bn.detected_language == "bn"

    ar = detect_script_and_language("رقم الفاتورة ١٠٤٢ المورد شركة النور الإجمالي ٥٠٠ ريال")
    assert ar.detected_script == ScriptType.ARABIC
    assert ar.detected_language == "ar"

    zh = detect_script_and_language("发票号码 2026001 供应商 华兴科技有限公司 总计 1500.00 元")
    assert zh.detected_script == ScriptType.CJK
    assert zh.detected_language == "zh"


def test_primary_and_secondary_script_with_latin_codes():
    # Chinese invoice with Latin IDs/currency (ZH-101, CNY) must retain primary CJK + secondary LATIN
    zh_inv = detect_script_and_language("华兴科技有限公司\n发票号:ZH-101\n总计:1130.00\n币种:CNY")
    assert zh_inv.primary_script == ScriptType.CJK
    assert "LATIN" in zh_inv.secondary_scripts
    assert zh_inv.detected_script == ScriptType.CJK
    assert zh_inv.detected_language == "zh"


def test_short_text_stays_unknown():
    res = detect_script_and_language("INV-1")
    assert res.detected_language == "unknown"
    assert res.language_confidence is None


def test_raw_text_preserved_separate_from_nfc_normalized():
    nfd_str = unicodedata.normalize("NFD", "Cafe\u0301 Invoice ১২৩")
    nfc_norm = normalize_unicode_text(nfd_str, normalize_digits=True)
    assert nfd_str != nfc_norm
    assert "Café" in nfc_norm
    assert "123" in nfc_norm
    assert normalize_digits_only("١٢٣.٥٠") == "123.50"
