"""Run labeled extraction evaluation against live Groq LLM (skipping 1000p/20p throughput PDFs)."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT / "backend"))

from app.config import Settings
from app.financial.mapper import map_llm_invoice_to_normalized
from app.schemas.common import DocumentCategory
from app.universal.extractor import extract_invoice_structured
from app.universal.pdf_extractor import extract_image_file_pages, stream_pdf_pages
from app.universal.segmentation import segment_pages

FIELDS = ["invoice_number", "invoice_date", "supplier_name", "customer_name", "currency", "displayed_subtotal", "tax_amount", "total"]


def main() -> None:
    dataset_dir = ROOT / "eval" / "dataset"
    gt = json.loads((dataset_dir / "ground_truth.json").read_text(encoding="utf-8"))
    settings = Settings(_env_file=str(ROOT / ".env"))
    assert settings.llm_api_key, "LLM_API_KEY must be set in .env"

    hits = {k: {f: 0 for f in FIELDS} for k in ("digital_pdf", "scanned")}
    totals = {k: 0 for k in ("digital_pdf", "scanned")}
    exact = {k: 0 for k in ("digital_pdf", "scanned")}
    latencies = {k: [] for k in ("digital_pdf", "scanned")}
    prompt_tokens = 0
    completion_tokens = 0
    ml_results = {}

    for s in gt["samples"]:
        fp = dataset_dir / s["file"]
        kind = s["kind"]
        if kind in {"digital_pdf", "scanned_pdf", "scanned_image"}:
            t0 = time.perf_counter()
            if kind == "digital_pdf":
                pages = list(stream_pdf_pages(fp))
                bucket = "digital_pdf"
            elif kind == "scanned_pdf":
                pages = list(stream_pdf_pages(fp))
                bucket = "scanned"
            else:
                pages = extract_image_file_pages(fp)
                bucket = "scanned"

            segs = segment_pages(pages)
            llm_out = extract_invoice_structured(segs[0].raw_text, DocumentCategory.INVOICE, settings=settings)
            norm = map_llm_invoice_to_normalized(llm_out.parsed, segs[0].segment_ref)
            latencies[bucket].append(time.perf_counter() - t0)
            prompt_tokens += llm_out.prompt_tokens
            completion_tokens += llm_out.completion_tokens

            g = s["ground_truth"]
            totals[bucket] += 1
            all_ok = True
            for f in FIELDS:
                pred = getattr(norm, f)
                pred_s = pred.isoformat() if hasattr(pred, "isoformat") else (f"{pred:.2f}" if hasattr(pred, "quantize") else (str(pred) if pred is not None else None))
                exp_s = str(g.get(f)) if g.get(f) is not None else None
                if pred_s == exp_s:
                    hits[bucket][f] += 1
                else:
                    all_ok = False
            if all_ok:
                exact[bucket] += 1
        elif kind == "multilingual_text":
            raw_t = fp.read_text(encoding="utf-8")
            llm_out = extract_invoice_structured(raw_t, DocumentCategory.INVOICE, settings=settings)
            norm = map_llm_invoice_to_normalized(llm_out.parsed, fp.name)
            prompt_tokens += llm_out.prompt_tokens
            completion_tokens += llm_out.completion_tokens
            ml_results[s["language"]] = {
                "n": 1,
                "model": llm_out.model_or_parser_version,
                "invoice_number": norm.invoice_number,
                "supplier_name": norm.supplier_name,
                "total": f"{norm.total:.2f}" if norm.total is not None else None,
                "currency": norm.currency,
                "tokens_prompt": llm_out.prompt_tokens,
                "tokens_completion": llm_out.completion_tokens,
            }

    out = {
        "provider": settings.llm_provider,
        "model": settings.llm_model,
        "sample_counts": totals,
        "total_tokens_prompt": prompt_tokens,
        "total_tokens_completion": completion_tokens,
        "digital_pdf_field_accuracy": {f: round(hits["digital_pdf"][f] / max(totals["digital_pdf"], 1), 4) for f in FIELDS},
        "digital_pdf_invoice_exact_match": round(exact["digital_pdf"] / max(totals["digital_pdf"], 1), 4),
        "scanned_field_accuracy": {f: round(hits["scanned"][f] / max(totals["scanned"], 1), 4) for f in FIELDS},
        "scanned_invoice_exact_match": round(exact["scanned"] / max(totals["scanned"], 1), 4),
        "avg_time_sec": {k: round(sum(v) / len(v), 4) if v else None for k, v in latencies.items()},
        "multilingual_text_eval": ml_results,
    }
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
