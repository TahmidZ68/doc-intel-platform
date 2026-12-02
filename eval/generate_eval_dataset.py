"""Reproducible labeled evaluation dataset generator (with 1,000-page benchmark)."""
from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd
from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfgen import canvas


def _load_font(size: int = 24):
    for candidate in ("C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(candidate).exists():
            try:
                return ImageFont.truetype(candidate, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def _save_digital_invoice_pdf(path: Path, inv: dict[str, Any]) -> None:
    c = canvas.Canvas(str(path))
    c.drawString(72, 760, inv["supplier_name"])
    c.drawString(72, 740, f"Invoice Number: {inv['invoice_number']}")
    c.drawString(72, 720, f"Invoice Date: {inv['invoice_date']}")
    c.drawString(72, 700, f"Bill To: {inv['customer_name']}")
    c.drawString(72, 680, f"Currency: {inv['currency']}")
    y = 640
    for li in inv.get("line_items", []):
        c.drawString(72, y, f"{li['description']} | {li['quantity']} | {li['unit_price']} | {li['line_total']}")
        y -= 20
    c.drawString(72, 560, f"Subtotal: {inv['displayed_subtotal']}")
    if inv.get("tax_amount") is not None:
        c.drawString(72, 540, f"Tax: {inv['tax_amount']}")
    if inv.get("shipping_amount") is not None:
        c.drawString(72, 520, f"Shipping: {inv['shipping_amount']}")
    c.drawString(72, 500, f"Total: {inv['total']}")
    c.showPage()
    c.save()


def _save_scanned_invoice_image(path: Path, inv: dict[str, Any], rotate_deg: float = 0.0, fmt: str = "PNG") -> None:
    img = Image.new("RGB", (1200, 900), color="white")
    d = ImageDraw.Draw(img)
    font = _load_font(26)
    lines = [
        inv["supplier_name"],
        f"Invoice Number: {inv['invoice_number']}",
        f"Invoice Date: {inv['invoice_date']}",
        f"Bill To: {inv['customer_name']}",
        f"Currency: {inv['currency']}",
        f"Subtotal: {inv['displayed_subtotal']}",
        f"Tax: {inv['tax_amount']}",
        f"Total: {inv['total']}",
    ]
    y = 70
    for ln in lines:
        d.text((70, y), ln, fill="black", font=font)
        y += 65
    if rotate_deg:
        img = img.rotate(rotate_deg, expand=True, fillcolor="white")
    img.save(path, format=fmt)


def generate_dataset(out_dir: Path, include_1000p: bool = True) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    samples: list[dict[str, Any]] = []

    # 1. Clean digital PDFs (10 samples)
    for i in range(1, 11):
        sub = 100.0 * i
        tax = round(sub * 0.1, 2)
        tot = round(sub + tax, 2)
        inv = {
            "invoice_number": f"INV-DIG-{i:03d}",
            "invoice_date": f"2026-03-{10 + (i % 15):02d}",
            "supplier_name": f"Vendor Digital {i} Corp",
            "customer_name": f"Client Alpha {i}",
            "currency": "USD",
            "displayed_subtotal": f"{sub:.2f}",
            "tax_amount": f"{tax:.2f}",
            "total": f"{tot:.2f}",
            "line_items": [
                {"description": f"Cloud Service Tier {i}", "quantity": "2", "unit_price": f"{50.0 * i:.2f}", "line_total": f"{sub:.2f}"}
            ],
        }
        fp = out_dir / f"digital_inv_{i:02d}.pdf"
        _save_digital_invoice_pdf(fp, inv)
        samples.append({"file": fp.name, "kind": "digital_pdf", "language": "en", "ground_truth": inv})

    # 2. Scanned images & rotated/TIFF (8 samples)
    for i in range(1, 7):
        sub = 250.0 * i
        tax = round(sub * 0.15, 2)
        tot = round(sub + tax, 2)
        inv = {
            "invoice_number": f"INV-SCN-{i:03d}",
            "invoice_date": f"2026-04-{i:02d}",
            "supplier_name": f"Scan Supply {i} Ltd",
            "customer_name": "Metro Retail",
            "currency": "USD",
            "displayed_subtotal": f"{sub:.2f}",
            "tax_amount": f"{tax:.2f}",
            "total": f"{tot:.2f}",
        }
        ext = "tiff" if i == 6 else ("jpg" if i % 2 == 0 else "png")
        fp = out_dir / f"scan_inv_{i:02d}.{ext}"
        _save_scanned_invoice_image(fp, inv, rotate_deg=2.5 if i % 2 == 1 else 0.0, fmt="TIFF" if ext == "tiff" else ("JPEG" if ext == "jpg" else "PNG"))
        samples.append({"file": fp.name, "kind": "scanned_image", "language": "en", "ground_truth": inv})

    # 3. Scanned PDF (2 samples, including mixed digital+scanned)
    for i in range(1, 3):
        inv = {
            "invoice_number": f"INV-SPDF-{i:03d}",
            "invoice_date": "2026-04-12",
            "supplier_name": f"Scanned PDF Co {i}",
            "customer_name": "North Star",
            "currency": "EUR",
            "displayed_subtotal": "400.00",
            "tax_amount": "80.00",
            "total": "480.00",
        }
        img_tmp = out_dir / f"_tmp_scan_{i}.png"
        _save_scanned_invoice_image(img_tmp, inv)
        pdf_fp = out_dir / f"scanned_pdf_{i:02d}.pdf"
        c = canvas.Canvas(str(pdf_fp))
        c.drawImage(str(img_tmp), 40, 200, width=500, height=350)
        c.showPage()
        c.save()
        img_tmp.unlink(missing_ok=True)
        samples.append({"file": pdf_fp.name, "kind": "scanned_pdf", "language": "en", "ground_truth": inv})

    # 4. Spreadsheets (XLSX & UTF-16 CSV) paired for reconciliation
    rows_xlsx = [
        {"Invoice No": "INV-DIG-001", "Invoice Date": "2026-03-11", "Supplier": "Vendor Digital 1 Corp", "Customer": "Client Alpha 1", "Currency": "USD", "Subtotal": 100.00, "Tax": 10.00, "Total": 110.00},
        {"Invoice No": "INV-DIG-002", "Invoice Date": "2026-03-12", "Supplier": "Vendor Digital 2 Corp", "Customer": "Client Alpha 2", "Currency": "USD", "Subtotal": 210.00, "Tax": 10.00, "Total": 220.00},  # Seeded tax/subtotal discrepancy with matching total!
    ]
    xlsx_fp = out_dir / "reconcile_ledger.xlsx"
    with pd.ExcelWriter(xlsx_fp, engine="openpyxl") as w:
        pd.DataFrame(rows_xlsx).to_excel(w, sheet_name="Invoices", index=False)
    samples.append({"file": xlsx_fp.name, "kind": "spreadsheet_xlsx", "language": "en", "ground_truth_count": 2})

    csv_fp = out_dir / "reconcile_utf16.csv"
    csv_fp.write_bytes(pd.DataFrame(rows_xlsx).to_csv(index=False).encode("utf-16"))
    samples.append({"file": csv_fp.name, "kind": "spreadsheet_csv_utf16", "language": "en", "ground_truth_count": 2})

    # 5. Negative / Corrupt files (3 samples)
    (out_dir / "corrupt_fake.pdf").write_bytes(b"Not a real PDF file")
    (out_dir / "empty_zero.png").write_bytes(b"")
    (out_dir / "corrupt_binary.csv").write_bytes(bytes(range(0, 30)) * 10)
    samples.extend([
        {"file": "corrupt_fake.pdf", "kind": "corrupt_negative", "expected_accepted": False},
        {"file": "empty_zero.png", "kind": "corrupt_negative", "expected_accepted": False},
        {"file": "corrupt_binary.csv", "kind": "corrupt_negative", "expected_accepted": False},
    ])

    # 6. 20-page Scanned OCR PDF benchmark fixture (realistic OCR workload)
    scan_20_fp = out_dir / "benchmark_20p_scanned.pdf"
    c20 = canvas.Canvas(str(scan_20_fp))
    for p in range(1, 21):
        img_tmp = out_dir / f"_tmp_ocr_{p}.png"
        _save_scanned_invoice_image(
            img_tmp,
            {
                "supplier_name": f"OCR Batch Supplier {p}",
                "invoice_number": f"INV-OCR-{p:03d}",
                "invoice_date": "2026-04-01",
                "customer_name": "Metro Retail",
                "currency": "USD",
                "displayed_subtotal": "100.00",
                "tax_amount": "10.00",
                "total": "110.00",
            },
        )
        c20.drawImage(str(img_tmp), 40, 200, width=500, height=350)
        c20.showPage()
        img_tmp.unlink(missing_ok=True)
    c20.save()
    samples.append({"file": scan_20_fp.name, "kind": "benchmark_20p_scanned", "pages": 20})

    # 7. Multilingual CSV / text samples (en, bn, ar, zh)
    multilingual_samples = [
        ("en", "Invoice No: INV-EN-1\nDate: 2026-03-01\nSupplier: Northwind Traders\nSubtotal: 100.00\nTax: 10.00\nTotal: 110.00\nCurrency: USD"),
        ("bn", "চালান নং: BN-2026-01\nতারিখ: 2026-03-02\nসরবরাহকারী: পদ্মা এন্টারপ্রাইজ\nমোট: ১২৫০.০০\nমুদ্রা: BDT"),
        ("ar", "رقم الفاتورة: AR-2026-01\nتاريخ الفاتورة: 2026-03-03\nالمورد: شركة النور\nالإجمالي: ٥٠٠.٠٠\nالعملة: SAR"),
        ("zh", "发票号: ZH-2026-01\n开票日期: 2026-03-04\n供应商: 华兴科技有限公司\n小计: 1000.00\n税额: 130.00\n总计: 1130.00\n币种: CNY"),
    ]
    for lang_code, txt in multilingual_samples:
        fp_ml = out_dir / f"multilingual_{lang_code}.txt"
        fp_ml.write_text(txt, encoding="utf-8")
        samples.append({"file": fp_ml.name, "kind": "multilingual_text", "language": lang_code})

    # 8. 1,000-page Digital Multi-Invoice PDF benchmark fixture
    if include_1000p:
        big_pdf = out_dir / "benchmark_1000_pages.pdf"
        c = canvas.Canvas(str(big_pdf))
        for p in range(1, 1001):
            c.drawString(72, 760, f"Vendor Batch {(p % 25) + 1} LLC")
            c.drawString(72, 740, f"Page 1 of 1")
            c.drawString(72, 720, f"Invoice Number: INV-1K-{p:04d}")
            c.drawString(72, 700, "Invoice Date: 2026-03-15")
            c.drawString(72, 680, "Currency: USD")
            c.drawString(72, 650, f"Line Item {p} | 1 | 100.00 | 100.00")
            c.drawString(72, 620, "Subtotal: 100.00")
            c.drawString(72, 600, "Tax: 10.00")
            c.drawString(72, 580, "Total: 110.00")
            c.showPage()
        c.save()
        samples.append({"file": big_pdf.name, "kind": "benchmark_1000p_digital", "pages": 1000})

    gt = {"dataset_version": "1.0", "sample_count": len(samples), "samples": samples}
    (out_dir / "ground_truth.json").write_text(json.dumps(gt, indent=2), encoding="utf-8")
    return gt


if __name__ == "__main__":
    base = Path(__file__).resolve().parent / "dataset"
    res = generate_dataset(base, include_1000p=True)
    print(f"Generated {res['sample_count']} evaluation samples in {base}")
