"""End-to-end live integration verification against Docker Compose stack (Postgres 16, pgvector, Redis, Celery, FastAPI, Next.js)."""
from __future__ import annotations

import io
import json
import os
import time
from pathlib import Path

import httpx
import pandas as pd
import psycopg
from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfgen import canvas


API_URL = os.getenv("VERIFY_API_URL", "http://localhost:8002")
WEB_URL = os.getenv("VERIFY_WEB_URL", "http://localhost:3002")
PG_DSN = os.getenv("VERIFY_PG_DSN", "postgresql://docintel:docintel@localhost:5434/docintel")


def _make_pdf(inv_no: str, supplier: str, subtotal: str, tax: str, total: str, item_desc: str = "Widget Alpha") -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 760, supplier)
    c.drawString(72, 740, f"Invoice Number: {inv_no}")
    c.drawString(72, 720, "Invoice Date: 2026-03-18")
    c.drawString(72, 700, "Bill To: Horizon Enterprises")
    c.drawString(72, 680, "Currency: USD")
    c.drawString(72, 640, f"{item_desc} | 1 | {subtotal} | {subtotal}")
    c.drawString(72, 600, f"Subtotal: {subtotal}")
    c.drawString(72, 580, f"Tax: {tax}")
    c.drawString(72, 560, f"Total: {total}")
    c.showPage()
    c.save()
    return buf.getvalue()


def _make_excel(rows: list[dict]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        pd.DataFrame(rows).to_excel(w, sheet_name="Ledger", index=False)
    return buf.getvalue()


def _make_scan_png(lines: list[str], font_candidates: tuple[str, ...] = ("C:/Windows/Fonts/arial.ttf",)) -> bytes:
    img = Image.new("RGB", (1100, 750), color="white")
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default()
    for candidate in (*font_candidates, "C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(candidate).exists():
            try:
                font = ImageFont.truetype(candidate, size=28)
                break
            except Exception:
                pass
    y = 60
    for ln in lines:
        d.text((60, y), ln, fill="black", font=font)
        y += 60
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _poll_job(client: httpx.Client, job_id: str, timeout_s: float = 90.0) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        r = client.get(f"{API_URL}/api/v1/jobs/{job_id}")
        r.raise_for_status()
        data = r.json()
        if data["status"] in {"COMPLETED", "PARTIAL", "FAILED"}:
            return data
        time.sleep(1.0)
    raise TimeoutError(f"Job {job_id} did not finish within {timeout_s}s")


def main() -> None:
    report: dict = {}
    with httpx.Client(timeout=30.0) as client:
        # 1. Health, Readiness & OCR Capabilities
        h = client.get(f"{API_URL}/api/v1/health").json()
        rdy = client.get(f"{API_URL}/api/v1/ready").json()
        caps = client.get(f"{API_URL}/api/v1/health/capabilities").json()
        assert h["status"] == "ok", h
        assert rdy["status"] == "ready" and rdy["database"] == "connected" and rdy["redis"] == "connected", rdy
        report["health"] = {"ready": rdy, "capabilities": caps}

        # 2. Upload digital PDF (with mismatch), matching PDF, Excel ledger, UTF-16 CSV, Scanned PNG, Corrupt PDF
        pdf1 = _make_pdf("INV-LIVE-001", "Apex Global Corp", "500.00", "50.00", "575.00", "Live Widget A")
        pdf2 = _make_pdf("INV-LIVE-001", "Apex Global Corp", "500.00", "50.00", "550.00", "Live Widget A")
        xlsx = _make_excel([
            {"Invoice No": "INV-LIVE-001", "Invoice Date": "2026-03-18", "Supplier": "Apex Global Corp", "Customer": "Horizon Enterprises", "Currency": "USD", "Subtotal": 500.00, "Tax": 50.00, "Total": 550.00},
        ])
        csv_utf16 = "Invoice No,Invoice Date,Supplier,Currency,Subtotal,Tax,Total\nINV-LIVE-002,2026-03-19,Beta Co,USD,200.00,20.00,220.00\n".encode("utf-16")
        png_scan = _make_scan_png([
            "Gamma Logistics Ltd",
            "Invoice Number: INV-SCAN-LIVE-1",
            "Invoice Date: 2026-03-20",
            "Currency: USD",
            "Subtotal: 300.00",
            "Tax: 30.00",
            "Total: 330.00",
        ])

        up = client.post(
            f"{API_URL}/api/v1/documents/upload",
            files=[
                ("files", ("live_pdf_1.pdf", pdf1, "application/pdf")),
                ("files", ("live_pdf_2.pdf", pdf2, "application/pdf")),
                ("files", ("live_ledger.xlsx", xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
                ("files", ("live_utf16.csv", csv_utf16, "text/csv")),
                ("files", ("live_scan.png", png_scan, "image/png")),
                ("files", ("corrupt_live.pdf", b"not a real pdf", "application/pdf")),
            ],
        )
        assert up.status_code == 202, up.text
        items = up.json()["uploaded"]
        assert items[5]["accepted"] is False and items[5]["error_code"] == "INVALID_FILE_SIGNATURE", items[5]

        doc_ids = [it["document_id"] for it in items[:5]]
        job_ids = [it["job_id"] for it in items[:5]]
        job_results = [_poll_job(client, jid) for jid in job_ids]
        assert all(j["status"] == "COMPLETED" for j in job_results), job_results
        assert all(j["celery_task_id"] not in (None, "inline-fallback", "eager-inline") for j in job_results), job_results
        report["celery_jobs"] = [
            {
                "job_id": j["id"],
                "celery_task_id": j["celery_task_id"],
                "status": j["status"],
                "duration_ms": j["duration_ms"],
                "tokens_prompt": j["tokens_prompt"],
                "tokens_completion": j["tokens_completion"],
            }
            for j in job_results
        ]

        # 3. Verify validation + manual correction + immutable evidence + reprocessing
        d1 = client.get(f"{API_URL}/api/v1/documents/{doc_ids[0]}").json()
        fin1_id = d1["financial_records"][0]["id"]
        v1_id = d1["document"]["active_version_id"]
        fin_detail = client.get(f"{API_URL}/api/v1/financial-records/{fin1_id}").json()
        assert any(i["rule_code"] == "TOTAL_ARITHMETIC_MISMATCH" for i in fin_detail["validation_issues"])

        corr = client.patch(
            f"{API_URL}/api/v1/financial-records/{fin1_id}/correct",
            json={"header_updates": {"total": "550.00"}, "reason": "Live Docker E2E verification", "corrected_by": "integration_test"},
        )
        assert corr.status_code == 200, corr.text
        fin1_after = client.get(f"{API_URL}/api/v1/financial-records/{fin1_id}").json()
        # TOTAL_ARITHMETIC_MISMATCH must be cleared after correcting total; DUPLICATE_INVOICE remains because live_pdf_2 also has INV-LIVE-001
        remaining_rules = [i["rule_code"] for i in fin1_after["validation_issues"]]
        assert "TOTAL_ARITHMETIC_MISMATCH" not in remaining_rules, remaining_rules
        assert "DUPLICATE_INVOICE" in remaining_rules, remaining_rules

        # Also test non-duplicate PDF total correction clearing needs_review -> False
        run_tag = str(int(time.time()))[-6:]
        pdf_unique = _make_pdf(f"INV-LIVE-UNIQ-{run_tag}", f"Unique Vendor {run_tag} Inc", "400.00", "40.00", "499.00", "Unique Item")
        up_u = client.post(f"{API_URL}/api/v1/documents/upload", files=[("files", ("unique_live.pdf", pdf_unique, "application/pdf"))]).json()
        u_doc_id = up_u["uploaded"][0]["document_id"]
        _poll_job(client, up_u["uploaded"][0]["job_id"])
        u_fin_id = client.get(f"{API_URL}/api/v1/documents/{u_doc_id}").json()["financial_records"][0]["id"]
        u_corr = client.patch(
            f"{API_URL}/api/v1/financial-records/{u_fin_id}/correct",
            json={"header_updates": {"total": "440.00"}, "reason": "Clear unique math mismatch", "corrected_by": "integration_test"},
        )
        assert u_corr.status_code == 200 and u_corr.json()["needs_review"] is False, u_corr.text

        # Reprocess doc 0 -> v2
        rep = client.post(f"{API_URL}/api/v1/jobs/{job_ids[0]}/reprocess")
        assert rep.status_code == 202, rep.text
        rep_job = _poll_job(client, rep.json()["new_job_id"])
        assert rep_job["status"] == "COMPLETED", rep_job
        d1_v2 = client.get(f"{API_URL}/api/v1/documents/{doc_ids[0]}").json()
        v2_id = d1_v2["document"]["active_version_id"]
        assert v2_id != v1_id and len(d1_v2["versions"]) == 2
        # Correct v2 total to 550.00 as well so recon matches cleanly, OR keep v2 mismatch to verify discrepancy!
        report["versioning"] = {"v1_id": v1_id, "v2_id": v2_id, "versions_count": len(d1_v2["versions"])}

        # 4. PDF-to-PDF and PDF-to-Excel Reconciliation
        r_pdf_pdf = client.post(
            f"{API_URL}/api/v1/reconcile",
            json={"mode": "PDF_TO_PDF", "source_document_ids": [doc_ids[0]], "target_document_ids": [doc_ids[1]]},
        ).json()
        r_pdf_xls = client.post(
            f"{API_URL}/api/v1/reconcile",
            json={"mode": "PDF_TO_EXCEL", "source_document_ids": [doc_ids[1]], "target_document_ids": [doc_ids[2]]},
        ).json()
        assert r_pdf_pdf["summary"]["discrepancies"] == 1
        assert r_pdf_xls["summary"]["exact_matches"] == 1
        report["reconciliation"] = {"pdf_to_pdf": r_pdf_pdf["summary"], "pdf_to_excel": r_pdf_xls["summary"]}

        # 5. Search & Grounded RAG
        srch = client.get(f"{API_URL}/api/v1/search", params={"q": "Live Widget A"}).json()
        assert len(srch["results"]) >= 1
        assert all(r["version_id"] != v1_id for r in srch["results"] if r["document_id"] == doc_ids[0])
        ask = client.post(f"{API_URL}/api/v1/search/ask", json={"question": "What is the total amount across invoices?"}).json()
        assert ask["status"] == "ANSWERED"
        report["search_ask_status"] = ask["status"]

        # 5b. Multilingual OCR live check (rendered PNGs for en, bn, shaped RTL ar, zh uploaded to Docker worker)
        shaped_ar_path = Path(__file__).resolve().parent / "arabic_debug" / "shaped_rtl_ar.png"
        ar_bytes = (
            shaped_ar_path.read_bytes()
            if shaped_ar_path.exists()
            else _make_scan_png(["شركة النور", "رقم الفاتورة: AR-101", "الإجمالي: 500.00", "العملة: SAR"], ("C:/Windows/Fonts/tahoma.ttf",))
        )
        ml_specs = [
            ("en", _make_scan_png(["Northwind Traders", "Invoice Number: INV-ML-EN-1", "Total: 150.00", "Currency: USD"], ("C:/Windows/Fonts/arial.ttf",))),
            ("bn", _make_scan_png(["পদ্মা এন্টারপ্রাইজ", "চালান নং: BN-101", "মোট: ১২৫০.০০", "মুদ্রা: BDT"], ("C:/Windows/Fonts/Nirmala.ttc",))),
            ("ar", ar_bytes),
            ("zh", _make_scan_png(["华兴科技有限公司", "发票号: ZH-101", "总计: 1130.00", "币种: CNY"], ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simsun.ttc"))),
        ]
        ml_files = [
            ("files", (f"ml_scan_{lang}.png", img_bytes, "image/png"))
            for lang, img_bytes in ml_specs
        ]
        up_ml = client.post(f"{API_URL}/api/v1/documents/upload", files=ml_files).json()["uploaded"]
        ml_report = {}
        for (lang, _), item in zip(ml_specs, up_ml):
            j_res = _poll_job(client, item["job_id"])
            det = client.get(f"{API_URL}/api/v1/documents/{item['document_id']}").json()
            p0 = det["pages"][0] if det["pages"] else {}
            fin0 = det["financial_records"][0] if det["financial_records"] else {}
            ext0 = det["extraction_results"][0] if det["extraction_results"] else {}
            ml_report[lang] = {
                "job_status": j_res["status"],
                "ocr_engine": p0.get("ocr_engine"),
                "ocr_confidence": p0.get("ocr_confidence"),
                "model_or_parser_version": ext0.get("model_or_parser_version"),
                "tokens_prompt": j_res.get("tokens_prompt"),
                "tokens_completion": j_res.get("tokens_completion"),
                "detected_script": det["document"]["detected_script"],
                "detected_language": det["document"]["detected_language"],
                "extracted_invoice_number": fin0.get("invoice_number"),
                "extracted_total": fin0.get("total"),
                "extracted_currency": fin0.get("currency"),
                "raw_text": p0.get("raw_text") or "",
            }
        report["multilingual_docker_ocr"] = ml_report

        # 6. Next.js Live Routes Check
        ui_statuses = {}
        for route in ["/", "/documents", "/review", "/reconcile", "/search", "/monitoring"]:
            resp = client.get(f"{WEB_URL}{route}")
            ui_statuses[route] = resp.status_code
            assert resp.status_code == 200, f"Frontend route {route} returned {resp.status_code}"
        report["frontend_routes"] = ui_statuses

    # 7. Real PostgreSQL Trigger & Schema Verification
    with psycopg.connect(PG_DSN) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT extname FROM pg_extension WHERE extname = 'vector';")
            assert cur.fetchone() is not None, "pgvector extension missing"

            cur.execute("SELECT version_num FROM alembic_version;")
            alembic_ver = cur.fetchone()
            assert alembic_ver is not None, "alembic_version missing"

            cur.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE';")
            tbl_count = cur.fetchone()[0]

            trig_results = {}
            for tbl in ("audit_logs", "manual_corrections", "extraction_evidence"):
                trig_results[tbl] = {}
                for op_name, sql_stmt in [
                    ("update", f"UPDATE {tbl} SET id = id WHERE id = (SELECT id FROM {tbl} LIMIT 1);"),
                    ("delete", f"DELETE FROM {tbl} WHERE id = (SELECT id FROM {tbl} LIMIT 1);"),
                ]:
                    try:
                        cur.execute("SAVEPOINT sp_test;")
                        cur.execute(sql_stmt)
                        cur.execute("RELEASE SAVEPOINT sp_test;")
                        trig_results[tbl][op_name] = "UNEXPECTED_ALLOWED"
                    except psycopg.errors.RaiseException as exc:
                        cur.execute("ROLLBACK TO SAVEPOINT sp_test;")
                        trig_results[tbl][op_name] = f"BLOCKED: {str(exc).splitlines()[0]}"

            report["postgres"] = {
                "alembic_version": alembic_ver[0],
                "public_tables_plus_alembic": tbl_count,
                "immutability_triggers": trig_results,
            }

    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
