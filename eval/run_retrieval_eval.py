"""Labeled retrieval benchmark for hybrid search (keyword + SHA-256 hash-fallback semantic + metadata filters).

Note: When no dedicated dense neural embeddings API is configured (such as Groq free tier),
vector search operates over deterministic hash-projection embeddings rather than pretrained
neural semantic vectors. This benchmark measures exact Recall@5, Precision@5, and MRR under
that active configuration and separates keyword vs. hash-fallback vs. hybrid RRF scores.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.db.base import Base
from app.db.models import Document, DocumentChunk, DocumentVersion, ExtractionResult, FinancialRecord
from app.platform.search import chunk_text_segments, compute_embeddings, hybrid_search_documents
from app.universal.language import normalize_unicode_text


CORPUS = [
    {
        "doc_id": "doc_en_cloud",
        "filename": "acme_cloud_invoice.pdf",
        "language": "en",
        "category": "INVOICE",
        "invoice_number": "INV-2026-101",
        "invoice_date": date(2026, 3, 5),
        "supplier": "Acme Cloud Hosting Ltd",
        "total": Decimal("1450.00"),
        "text": "Acme Cloud Hosting Ltd Invoice INV-2026-101 Date 2026-03-05 GPU cluster compute reservation SLA credit applied Total 1450.00 USD",
    },
    {
        "doc_id": "doc_en_freight",
        "filename": "atlantic_freight_inv.pdf",
        "language": "en",
        "category": "INVOICE",
        "invoice_number": "INV-2026-102",
        "invoice_date": date(2026, 3, 18),
        "supplier": "Atlantic Maritime Freight",
        "total": Decimal("820.50"),
        "text": "Atlantic Maritime Freight Invoice INV-2026-102 Container shipping Rotterdam to Chittagong customs clearance Total 820.50 USD",
    },
    {
        "doc_id": "doc_bn_office",
        "filename": "dhaka_stationery_bn.pdf",
        "language": "bn",
        "category": "INVOICE",
        "invoice_number": "BN-9001",
        "invoice_date": date(2026, 3, 12),
        "supplier": "পদ্মা স্টেশনারি",
        "total": Decimal("5200.00"),
        "text": "পদ্মা স্টেশনারি চালান নং BN-9001 তারিখ ২০২৬-০৩-১২ প্রিন্টার কাগজ এবং টোনার সরবরাহ মোট ৫২০০.০০ টাকা BDT",
    },
    {
        "doc_id": "doc_ar_solar",
        "filename": "riyadh_solar_ar.pdf",
        "language": "ar",
        "category": "INVOICE",
        "invoice_number": "AR-4402",
        "invoice_date": date(2026, 4, 2),
        "supplier": "شركة الرياض للطاقة",
        "total": Decimal("18400.00"),
        "text": "شركة الرياض للطاقة فاتورة رقم AR-4402 ألواح شمسية وبطاريات تخزين الضريبة الإجمالي 18400.00 SAR",
    },
    {
        "doc_id": "doc_zh_chip",
        "filename": "shenzhen_pcb_zh.pdf",
        "language": "zh",
        "category": "INVOICE",
        "invoice_number": "CN-7788",
        "invoice_date": date(2026, 4, 9),
        "supplier": "深圳智芯电子有限公司",
        "total": Decimal("9600.00"),
        "text": "深圳智芯电子有限公司 发票号 CN-7788 嵌入式主控芯片 PCB装配 税额 总计 9600.00 CNY",
    },
    {
        "doc_id": "doc_po_hardware",
        "filename": "po_workstations.pdf",
        "language": "en",
        "category": "PURCHASE_ORDER",
        "invoice_number": "PO-2026-501",
        "invoice_date": date(2026, 2, 20),
        "supplier": "Apex Workstations Inc",
        "total": Decimal("4200.00"),
        "text": "Purchase Order PO-2026-501 Apex Workstations Inc 4 Linux developer laptops NVMe storage Total 4200.00 USD",
    },
    {
        "doc_id": "doc_receipt_travel",
        "filename": "airport_shuttle_receipt.png",
        "language": "en",
        "category": "RECEIPT",
        "invoice_number": "RCPT-319",
        "invoice_date": date(2026, 3, 28),
        "supplier": "Metro Transit Express",
        "total": Decimal("45.00"),
        "text": "Metro Transit Express Receipt RCPT-319 Airport shuttle transfer terminal B Paid 45.00 USD",
    },
    {
        "doc_id": "doc_ledger_q1",
        "filename": "q1_vendor_settlements.xlsx",
        "language": "en",
        "category": "INVOICE",
        "invoice_number": "INV-2026-101",
        "invoice_date": date(2026, 3, 5),
        "supplier": "Acme Cloud Hosting Ltd",
        "total": Decimal("1450.00"),
        "text": "Sheet Settlements Row 2 Acme Cloud Hosting Ltd INV-2026-101 GPU cluster compute reservation Total 1450.00 USD",
    },
]


QUERIES = [
    {"query": "GPU cluster compute reservation", "relevant_docs": {"doc_en_cloud", "doc_ledger_q1"}, "filters": {}},
    {"query": "Rotterdam customs clearance container", "relevant_docs": {"doc_en_freight"}, "filters": {}},
    {"query": "প্রিন্টার কাগজ টোনার", "relevant_docs": {"doc_bn_office"}, "filters": {"language": "bn"}},
    {"query": "ألواح شمسية الرياض", "relevant_docs": {"doc_ar_solar"}, "filters": {"language": "ar"}},
    {"query": "嵌入式主控芯片 PCB", "relevant_docs": {"doc_zh_chip"}, "filters": {"language": "zh"}},
    {"query": "Linux developer laptops NVMe", "relevant_docs": {"doc_po_hardware"}, "filters": {"category": "PURCHASE_ORDER"}},
    {"query": "Airport shuttle transfer", "relevant_docs": {"doc_receipt_travel"}, "filters": {}},
    {"query": "Acme Cloud", "relevant_docs": {"doc_en_cloud", "doc_ledger_q1"}, "filters": {"invoice_number": "INV-2026-101", "min_amount": 1000, "max_amount": 2000}},
    {"query": "INV-2026-102", "relevant_docs": {"doc_en_freight"}, "filters": {"date_from": "2026-03-15", "date_to": "2026-03-25"}},
    {"query": "Riyadh", "relevant_docs": set(), "filters": {"max_amount": 500}},
]


def main() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    cfg = Settings(llm_provider="groq", llm_api_key="", embedding_api_key="")

    with SessionLocal() as db:
        for item in CORPUS:
            doc = Document(
                id=item["doc_id"],
                filename=item["filename"],
                file_ext=item["filename"].rsplit(".", 1)[-1],
                mime_type="application/pdf",
                file_size_bytes=1024,
                sha256_hash=item["doc_id"],
                storage_path=f"/tmp/{item['filename']}",
                detected_language=item["language"],
                category=item["category"],
                status="COMPLETED",
            )
            db.add(doc)
            ver = DocumentVersion(
                id=f"{item['doc_id']}_v1",
                document_id=item["doc_id"],
                version_number=1,
                pipeline_version="pipeline_v1.0",
                is_active=True,
            )
            db.add(ver)
            doc.active_version_id = ver.id
            db.flush()

            ext_res = ExtractionResult(
                id=f"{item['doc_id']}_ext1",
                document_id=item["doc_id"],
                version_id=ver.id,
                segment_ref="page_1",
                boundary_confidence=1.0,
                boundary_status="CLEAR",
                schema_type="FinancialRecord",
                raw_json={"invoice_number": item["invoice_number"], "total": str(item["total"])},
                model_or_parser_version="eval_fixture_v1",
                prompt_version="eval_v1",
                confidence_heuristic=1.0,
            )
            db.add(ext_res)
            db.flush()

            db.add(
                FinancialRecord(
                    document_id=item["doc_id"],
                    version_id=ver.id,
                    extraction_result_id=ext_res.id,
                    source_location="page_1",
                    record_subtype=item["category"],
                    invoice_number=item["invoice_number"],
                    normalized_invoice_number=item["invoice_number"].replace("-", ""),
                    invoice_date=item["invoice_date"],
                    supplier_name=item["supplier"],
                    normalized_supplier=item["supplier"].lower(),
                    currency="USD",
                    total=item["total"],
                    needs_review=False,
                    review_status="UNREVIEWED",
                )
            )
            norm = normalize_unicode_text(item["text"], normalize_digits=True)
            chunks = chunk_text_segments([("page_1", item["language"], item["text"], norm)])
            embs = compute_embeddings([c["normalized_content"] for c in chunks], settings=cfg)
            for c, emb in zip(chunks, embs):
                db.add(
                    DocumentChunk(
                        document_id=item["doc_id"],
                        version_id=ver.id,
                        page_or_sheet_ref=c["page_or_sheet_ref"],
                        chunk_index=c["chunk_index"],
                        detected_language=c["detected_language"],
                        raw_content=c["raw_content"],
                        normalized_content=c["normalized_content"],
                        embedding=emb,
                    )
                )
        db.commit()

        mode_metrics: dict[str, dict[str, float]] = {}
        for mode in ("keyword", "semantic", "hybrid"):
            recalls: list[float] = []
            precisions: list[float] = []
            rrs: list[float] = []
            zero_fp_pass = 0
            zero_fp_total = 0

            for qspec in QUERIES:
                res = hybrid_search_documents(
                    db,
                    qspec["query"],
                    mode=mode,
                    limit=5,
                    settings=cfg,
                    **qspec["filters"],
                )
                ret_docs = []
                for r in res:
                    if r["document_id"] not in ret_docs:
                        ret_docs.append(r["document_id"])
                rel = qspec["relevant_docs"]
                if not rel:
                    zero_fp_total += 1
                    if not ret_docs:
                        zero_fp_pass += 1
                    continue
                hits = [d for d in ret_docs if d in rel]
                recalls.append(len(hits) / len(rel))
                precisions.append(len(hits) / len(ret_docs) if ret_docs else 0.0)
                rr = 0.0
                for idx, d in enumerate(ret_docs, start=1):
                    if d in rel:
                        rr = 1.0 / idx
                        break
                rrs.append(rr)

            mode_metrics[mode] = {
                "queries_with_positives": len(recalls),
                "mean_recall_at_5": round(sum(recalls) / max(len(recalls), 1), 4),
                "mean_precision_at_5": round(sum(precisions) / max(len(precisions), 1), 4),
                "mrr": round(sum(rrs) / max(len(rrs), 1), 4),
                "negative_filter_exact_empty_rate": round(zero_fp_pass / max(zero_fp_total, 1), 4),
            }

    out = {
        "corpus_documents": len(CORPUS),
        "labeled_queries": len(QUERIES),
        "embedding_backend": "deterministic_sha256_hash_projection_1536d",
        "metrics_by_mode": mode_metrics,
    }
    out_path = ROOT / "eval" / "results" / "retrieval_eval.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
