"""Targeted, rate-limit-aware live Groq smoke test covering 7 release-gate cases.

Covers:
1. Digital PDF (eval/dataset/digital_inv_01.pdf)
2. Scanned invoice image (eval/dataset/scan_inv_01.png via OCR)
3. Bengali text fixture (eval/dataset/multilingual_bn.txt)
4. Arabic text fixture (eval/dataset/multilingual_ar.txt)
5. Chinese text fixture (eval/dataset/multilingual_zh.txt)
6. Missing customer field (invoice text explicitly omitting customer_name)
7. Malformed / unavailable LLM failure handling (isolated negative checks without inventing values)

Never prints or persists API keys.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.config import Settings
from app.schemas.common import DocumentCategory
from app.universal.extractor import extract_invoice_structured
from app.universal.pdf_extractor import extract_image_file_pages, stream_pdf_pages


def _run_case(label: str, raw_text: str, cfg: Settings) -> dict:
    t0 = time.perf_counter()
    try:
        out = extract_invoice_structured(raw_text, DocumentCategory.INVOICE, settings=cfg)
        dt = round(time.perf_counter() - t0, 3)
        p = out.parsed
        return {
            "case": label,
            "status": "OK",
            "model": out.model_or_parser_version,
            "used_llm": out.used_llm,
            "prompt_tokens": out.prompt_tokens,
            "completion_tokens": out.completion_tokens,
            "elapsed_seconds": dt,
            "invoice_number": p.invoice_number,
            "supplier_name": p.supplier_name,
            "customer_name": p.customer_name,
            "currency": p.currency,
            "total": str(p.total) if p.total is not None else None,
            "missing_reasons": {k: v.value for k, v in p.missing_reasons.items()},
        }
    except Exception as exc:
        dt = round(time.perf_counter() - t0, 3)
        return {
            "case": label,
            "status": "ERROR",
            "elapsed_seconds": dt,
            "error_type": type(exc).__name__,
            "error_message": str(exc)[:240],
        }


def main() -> None:
    cfg = Settings(_env_file=str(ROOT / ".env"))
    if not cfg.llm_api_key:
        raise RuntimeError("LLM_API_KEY is not set in .env; cannot run live Groq smoke test.")

    results: list[dict] = []

    # 1. Digital PDF
    dig_pages = list(stream_pdf_pages(ROOT / "eval" / "dataset" / "digital_inv_01.pdf"))
    dig_text = "\n".join(p.raw_text for p in dig_pages)
    results.append(_run_case("digital_pdf", dig_text, cfg))
    time.sleep(1.5)

    # 2. Scanned image (OCR -> Groq)
    scan_pages = extract_image_file_pages(ROOT / "eval" / "dataset" / "scan_inv_01.png")
    scan_text = "\n".join(p.raw_text for p in scan_pages)
    results.append(_run_case("scanned_image_ocr", scan_text, cfg))
    time.sleep(1.5)

    # 3-5. Multilingual Bengali, Arabic, Chinese
    for code, fname in [("bengali", "multilingual_bn.txt"), ("arabic", "multilingual_ar.txt"), ("chinese", "multilingual_zh.txt")]:
        txt = (ROOT / "eval" / "dataset" / fname).read_text(encoding="utf-8")
        results.append(_run_case(code, txt, cfg))
        time.sleep(1.5)

    # 6. Missing customer field (verify null + missing_reasons instead of fabrication)
    missing_cust_text = (
        "Nordic Cloud Services AB\n"
        "Invoice Number: INV-NO-CUST-77\n"
        "Invoice Date: 2026-05-10\n"
        "Currency: EUR\n"
        "Subtotal: 200.00\n"
        "Tax: 40.00\n"
        "Total: 240.00\n"
    )
    results.append(_run_case("missing_customer_field", missing_cust_text, cfg))

    # 7. Unavailable endpoint + malformed response behavior (without wasting retries)
    bad_cfg = Settings(
        llm_provider="groq",
        llm_api_key="invalid-smoke-test-token",
        llm_base_url="http://127.0.0.1:1/v1",
        llm_model=cfg.llm_model,
        llm_timeout_seconds=2,
    )
    t0 = time.perf_counter()
    unavail_entry: dict
    try:
        extract_invoice_structured("Invoice INV-ERR-1 Total: 50.00", DocumentCategory.INVOICE, settings=bad_cfg)
        unavail_entry = {"case": "unavailable_llm_endpoint", "status": "UNEXPECTED_OK"}
    except Exception as exc:
        unavail_entry = {
            "case": "unavailable_llm_endpoint",
            "status": "FAILED_SAFELY_RAISED",
            "elapsed_seconds": round(time.perf_counter() - t0, 3),
            "error_type": type(exc).__name__,
            "error_message": str(exc)[:200],
        }
    results.append(unavail_entry)

    # Also test malformed non-JSON / empty content handling under configured Groq settings shape
    import openai
    orig_openai = openai.OpenAI
    try:
        class _BadJsonCompletions:
            def create(self, **kwargs):
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content="{not_valid_json"))],
                    usage=None,
                )
        class _BadBeta:
            def parse(self, **kwargs):
                raise RuntimeError("unsupported")
        class _FakeBadOpenAI:
            def __init__(self, **kwargs):
                self.chat = SimpleNamespace(completions=_BadJsonCompletions())
                self.beta = SimpleNamespace(chat=SimpleNamespace(completions=_BadBeta()))
        openai.OpenAI = _FakeBadOpenAI
        try:
            extract_invoice_structured("Invoice INV-BADJSON-1", DocumentCategory.INVOICE, settings=cfg)
            results.append({"case": "malformed_llm_json", "status": "UNEXPECTED_OK"})
        except Exception as exc:
            results.append({
                "case": "malformed_llm_json",
                "status": "FAILED_SAFELY_RAISED",
                "error_type": type(exc).__name__,
                "error_message": str(exc)[:200],
            })
    finally:
        openai.OpenAI = orig_openai

    total_p = sum(r.get("prompt_tokens", 0) for r in results)
    total_c = sum(r.get("completion_tokens", 0) for r in results)
    summary = {
        "configured_provider": cfg.llm_provider,
        "configured_model": cfg.llm_model,
        "total_prompt_tokens": total_p,
        "total_completion_tokens": total_c,
        "cases": results,
    }
    out_path = ROOT / "eval" / "results" / "groq_smoke_results.json"
    out_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
