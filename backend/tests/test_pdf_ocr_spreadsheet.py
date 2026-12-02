from __future__ import annotations

import io
from pathlib import Path

import pandas as pd
from PIL import Image, ImageDraw
from reportlab.pdfgen import canvas

from app.financial.mapper import map_spreadsheet_to_financial_records
from app.universal.pdf_extractor import extract_image_file_pages, stream_pdf_pages
from app.universal.spreadsheet import parse_spreadsheet


def test_mixed_digital_and_scanned_pdf_routing(tmp_path: Path):
    pdf_path = tmp_path / "mixed.pdf"
    # Page 1: digital text; Page 2: raster image only (scanned page)
    img = Image.new("RGB", (600, 300), color="white")
    draw = ImageDraw.Draw(img)
    draw.text((40, 40), "INVOICE NO: SCAN-991\nTOTAL: 450.00 USD", fill="black")
    img_path = tmp_path / "scan_page.png"
    img.save(img_path)

    c = canvas.Canvas(str(pdf_path))
    c.drawString(72, 740, "Digital Invoice INV-DIG-101 Supplier: Alpha Corp Total: 300.00 USD")
    c.showPage()
    c.drawImage(str(img_path), 50, 400, width=400, height=200)
    c.showPage()
    c.save()

    pages = list(stream_pdf_pages(pdf_path))
    assert len(pages) == 2
    assert pages[0].extraction_route == "DIGITAL"
    assert "INV-DIG-101" in pages[0].raw_text
    assert pages[1].extraction_route in {"OCR_RAPIDOCR", "OCR_TESSERACT", "PREPROCESS_OCR"}
    assert pages[1].status in {"COMPLETED", "FAILED"}


def test_multiframe_tiff_extracts_all_frames(tmp_path: Path):
    tiff_path = tmp_path / "multi.tiff"
    f1 = Image.new("RGB", (400, 200), color="white")
    ImageDraw.Draw(f1).text((20, 40), "Page 1 Invoice 100", fill="black")
    f2 = Image.new("RGB", (400, 200), color="white")
    ImageDraw.Draw(f2).text((20, 40), "Page 2 Invoice 200", fill="black")
    f1.save(tiff_path, save_all=True, append_images=[f2], format="TIFF")

    pages = extract_image_file_pages(tiff_path)
    assert len(pages) == 2
    assert pages[0].page_or_sheet_ref == "frame_1"
    assert pages[1].page_or_sheet_ref == "frame_2"


def test_multisheet_xlsx_with_banner_rows_and_line_grouping(tmp_path: Path):
    xlsx_path = tmp_path / "multi_sheet.xlsx"
    # Sheet with 2 banner rows before actual headers + 2 line items under 1 invoice
    import openpyxl

    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Monthly_Invoices"
    ws1.append(["Company Financial Export - March 2026"])
    ws1.append([])
    ws1.append(["Invoice No", "Invoice Date", "Supplier", "Currency", "Description", "Quantity", "Unit Price", "Line Total", "Subtotal", "Tax", "Total"])
    ws1.append(["INV-55", "2026-03-15", "Delta Corp", "USD", "Server Node", 2, 250.0, 500.0, 800.0, 80.0, 880.0])
    ws1.append(["INV-55", "2026-03-15", "Delta Corp", "USD", "Support Plan", 1, 300.0, 300.0, 800.0, 80.0, 880.0])

    ws2 = wb.create_sheet("Summary")
    ws2.append(["Invoice No", "Total"])
    ws2.append(["INV-55", 880.0])
    wb.save(xlsx_path)

    sheets = parse_spreadsheet(xlsx_path, "xlsx")
    assert len(sheets) == 2
    mapped = map_spreadsheet_to_financial_records(sheets[0])
    assert len(mapped) == 1
    rec, ev = mapped[0]
    assert rec.invoice_number == "INV-55"
    assert len(rec.line_items) == 2
    assert any(e.row_index == 4 for e in ev)
