"""Empirical evaluation runner: measures extraction accuracy, digital vs OCR, reconciliation & 1000p benchmark."""
from __future__ import annotations

import json
import sys
import time
import tracemalloc
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings
from app.financial.mapper import map_llm_invoice_to_normalized, map_spreadsheet_to_financial_records
from app.financial.reconciliation import ReconcileRecordInput, reconcile_record_sets
from app.schemas.common import DocumentCategory
from app.universal.classifier import classify_document_text
from app.universal.extractor import extract_invoice_structured
from app.universal.ingestion import IngestionValidationError, validate_and_store_upload
from app.universal.language import detect_script_and_language, normalize_unicode_text
from app.universal.pdf_extractor import extract_image_file_pages, stream_pdf_pages
from app.universal.segmentation import segment_pages
from app.universal.spreadsheet import parse_spreadsheet


FIELDS = ["invoice_number", "invoice_date", "supplier_name", "customer_name", "currency", "displayed_subtotal", "tax_amount", "total"]


def run_eval(dataset_dir: Path) -> dict:
    gt = json.loads((dataset_dir / "ground_truth.json").read_text(encoding="utf-8"))
    settings = Settings(storage_dir=str(dataset_dir / "_tmp_storage"))

    field_hits = {k: {f: 0 for f in FIELDS} for k in ("digital_pdf", "scanned")}
    field_totals = {k: 0 for k in ("digital_pdf", "scanned")}
    invoice_exact = {k: 0 for k in ("digital_pdf", "scanned")}
    timings = {k: [] for k in ("digital_pdf", "scanned", "spreadsheet")}
    success_count = 0
    failure_count = 0
    corrupt_blocked = 0
    corrupt_total = 0

    digital_records_for_recon: list[ReconcileRecordInput] = []
    excel_records_for_recon: list[ReconcileRecordInput] = []
    multilingual_results: dict[str, dict] = {}

    for s in gt["samples"]:
        fp = dataset_dir / s["file"]
        kind = s["kind"]

        if kind == "multilingual_text":
            raw_t = fp.read_text(encoding="utf-8")
            norm_t = normalize_unicode_text(raw_t, normalize_digits=True)
            ld = detect_script_and_language(norm_t)
            llm_out = extract_invoice_structured(raw_t, DocumentCategory.INVOICE, settings=settings)
            rec = map_llm_invoice_to_normalized(llm_out.parsed, fp.name)
            multilingual_results[s["language"]] = {
                "n": 1,
                "detected_script": ld.detected_script.value,
                "detected_language": ld.detected_language,
                "language_match": ld.detected_language == s["language"],
                "extracted_invoice_number": rec.invoice_number,
                "extracted_total": str(rec.total) if rec.total is not None else None,
                "extracted_currency": rec.currency,
            }
            continue

        if kind == "corrupt_negative":
            corrupt_total += 1
            try:
                validate_and_store_upload(fp.name, fp.read_bytes(), settings=settings)
            except IngestionValidationError:
                corrupt_blocked += 1
            continue

        if kind in {"benchmark_1000p_digital", "benchmark_20p_scanned"}:
            continue

        t0 = time.perf_counter()
        try:
            if kind == "digital_pdf":
                pages = list(stream_pdf_pages(fp))
                bucket = "digital_pdf"
            elif kind == "scanned_pdf":
                pages = list(stream_pdf_pages(fp))
                bucket = "scanned"
            elif kind == "scanned_image":
                pages = extract_image_file_pages(fp)
                bucket = "scanned"
            elif kind.startswith("spreadsheet"):
                ext = "xlsx" if "xlsx" in kind else "csv"
                sheets = parse_spreadsheet(fp, ext)
                for sh in sheets:
                    mapped = map_spreadsheet_to_financial_records(sh)
                    for idx, (rec, _) in enumerate(mapped):
                        if kind == "spreadsheet_xlsx":
                            excel_records_for_recon.append(
                                ReconcileRecordInput(record_id=f"xls_{idx}", document_id="xls", version_id="v1", filename=fp.name, record=rec)
                            )
                timings["spreadsheet"].append(time.perf_counter() - t0)
                success_count += 1
                continue
            else:
                continue

            if any(p.status == "FAILED" for p in pages):
                failure_count += 1
                timings[bucket].append(time.perf_counter() - t0)
                continue

            segs = segment_pages(pages)
            cls_out = classify_document_text(segs[0].normalized_text)
            llm_out = extract_invoice_structured(segs[0].raw_text, DocumentCategory.INVOICE, settings=settings)
            norm = map_llm_invoice_to_normalized(llm_out.parsed, segs[0].segment_ref)
            elapsed = time.perf_counter() - t0
            timings[bucket].append(elapsed)
            success_count += 1

            if kind == "digital_pdf" and norm.invoice_number in {"INV-DIG-001", "INV-DIG-002"}:
                digital_records_for_recon.append(
                    ReconcileRecordInput(record_id=norm.invoice_number, document_id=fp.name, version_id="v1", filename=fp.name, record=norm)
                )

            g = s["ground_truth"]
            field_totals[bucket] += 1
            all_ok = True
            for f in FIELDS:
                pred = getattr(norm, f)
                pred_s = pred.isoformat() if hasattr(pred, "isoformat") else (f"{pred:.2f}" if hasattr(pred, "quantize") else (str(pred) if pred is not None else None))
                exp_s = str(g.get(f)) if g.get(f) is not None else None
                if pred_s == exp_s:
                    field_hits[bucket][f] += 1
                else:
                    all_ok = False
            if all_ok:
                invoice_exact[bucket] += 1
        except Exception:
            failure_count += 1

    # Reconciliation evaluation (INV-DIG-001 exact match, INV-DIG-002 deceptive tax/subtotal mismatch)
    recon_report = None
    if digital_records_for_recon and excel_records_for_recon:
        recon_report = reconcile_record_sets(digital_records_for_recon, excel_records_for_recon)

    # 1,000-page streaming benchmark
    big_pdf = dataset_dir / "benchmark_1000_pages.pdf"
    bench_1000p = {}
    if big_pdf.exists():
        tracemalloc.start()
        t_1k = time.perf_counter()
        streamed = list(stream_pdf_pages(big_pdf))
        segs_1k = segment_pages(streamed)
        elapsed_1k = time.perf_counter() - t_1k
        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        bench_1000p = {
            "pages": len(streamed),
            "segments_detected": len(segs_1k),
            "elapsed_seconds": round(elapsed_1k, 3),
            "pages_per_minute": round((len(streamed) / max(elapsed_1k, 0.001)) * 60.0, 1),
            "peak_traced_memory_mb": round(peak_bytes / (1024 * 1024), 2),
        }

    # 20-page scanned OCR PDF benchmark
    scan_20_pdf = dataset_dir / "benchmark_20p_scanned.pdf"
    bench_20p_ocr = {}
    if scan_20_pdf.exists():
        tracemalloc.start()
        t_ocr = time.perf_counter()
        ocr_pages = list(stream_pdf_pages(scan_20_pdf))
        elapsed_ocr = time.perf_counter() - t_ocr
        _, peak_ocr = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        confs = [p.ocr_confidence for p in ocr_pages if p.ocr_confidence is not None]
        bench_20p_ocr = {
            "pages": len(ocr_pages),
            "elapsed_seconds": round(elapsed_ocr, 3),
            "pages_per_minute": round((len(ocr_pages) / max(elapsed_ocr, 0.001)) * 60.0, 1),
            "mean_ocr_confidence": round(sum(confs) / len(confs), 4) if confs else None,
            "peak_traced_memory_mb": round(peak_ocr / (1024 * 1024), 2),
        }

    return {
        "sample_counts": {"digital_pdf": field_totals["digital_pdf"], "scanned": field_totals["scanned"], "corrupt_negative": corrupt_total},
        "corrupt_rejected": f"{corrupt_blocked}/{corrupt_total}",
        "success_count": success_count,
        "failure_count": failure_count,
        "digital_pdf_field_accuracy": {f: round(field_hits["digital_pdf"][f] / max(field_totals["digital_pdf"], 1), 4) for f in FIELDS},
        "digital_pdf_invoice_exact_match": round(invoice_exact["digital_pdf"] / max(field_totals["digital_pdf"], 1), 4),
        "scanned_field_accuracy": {f: round(field_hits["scanned"][f] / max(field_totals["scanned"], 1), 4) for f in FIELDS},
        "scanned_invoice_exact_match": round(invoice_exact["scanned"] / max(field_totals["scanned"], 1), 4),
        "avg_time_sec": {k: round(sum(v) / len(v), 4) if v else None for k, v in timings.items()},
        "reconciliation_check": recon_report["summary"] if recon_report else None,
        "multilingual_text_eval": multilingual_results,
        "benchmark_20p_scanned_ocr": bench_20p_ocr,
        "benchmark_1000p_digital": bench_1000p,
    }


if __name__ == "__main__":
    d = Path(__file__).resolve().parent / "dataset"
    out = run_eval(d)
    print(json.dumps(out, indent=2))
