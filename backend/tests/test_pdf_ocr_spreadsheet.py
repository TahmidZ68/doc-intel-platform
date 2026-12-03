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


def _build_minimal_biff8_xls(rows: list[list], sheet_name: str = "Invoices") -> bytes:
    import struct

    def _rec(rt: int, d: bytes) -> bytes:
        return struct.pack("<HH", rt, len(d)) + d

    bof_wb = _rec(0x0809, struct.pack("<HHHHHH", 0x0600, 0x0005, 0x0DBB, 0x07CC, 0, 0))
    codepage = _rec(0x0042, struct.pack("<H", 1252))
    bof_sh = _rec(0x0809, struct.pack("<HHHHHH", 0x0600, 0x0010, 0x0DBB, 0x07CC, 0, 0))
    cells = bytearray()
    for r_idx, row in enumerate(rows):
        for c_idx, val in enumerate(row):
            if isinstance(val, (int, float)):
                cells += _rec(0x0203, struct.pack("<HHHd", r_idx, c_idx, 0, float(val)))
            elif val is not None:
                sb = str(val).encode("latin-1")
                cells += _rec(0x0204, struct.pack("<HHHHB", r_idx, c_idx, 0, len(sb), 0) + sb)
    sh_stream = bof_sh + bytes(cells) + _rec(0x000A, b"")
    name_b = sheet_name.encode("latin-1")
    bs_placeholder = _rec(0x0085, struct.pack("<IHBB", 0, 0, len(name_b), 0) + name_b)
    eof_wb = _rec(0x000A, b"")
    wb_offset = len(bof_wb) + len(codepage) + len(bs_placeholder) + len(eof_wb)
    bs_real = _rec(0x0085, struct.pack("<IHBB", wb_offset, 0, len(name_b), 0) + name_b)
    wb_bytes = bof_wb + codepage + bs_real + eof_wb + sh_stream

    pad_len = max(4096, ((len(wb_bytes) + 511) // 512) * 512)
    stream = wb_bytes + b"\x00" * (pad_len - len(wb_bytes))
    n_stream_secs = len(stream) // 512
    hdr = bytearray(512)
    hdr[0:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    struct.pack_into("<HHHHH", hdr, 0x18, 0x003E, 0x0003, 0xFFFE, 9, 6)
    struct.pack_into("<III", hdr, 0x2C, 1, 1, 0)
    struct.pack_into("<IIIII", hdr, 0x38, 4096, 0xFFFFFFFE, 0, 0xFFFFFFFE, 0)
    struct.pack_into("<109I", hdr, 0x4C, *([0] + [0xFFFFFFFF] * 108))
    fat = [0xFFFFFFFF] * 128
    fat[0] = 0xFFFFFFFD
    fat[1] = 0xFFFFFFFE
    for i in range(n_stream_secs):
        sec = 2 + i
        fat[sec] = (sec + 1) if i < n_stream_secs - 1 else 0xFFFFFFFE
    fat_sec = struct.pack("<128I", *fat)
    dir_sec = bytearray(512)

    def _entry(off: int, name: str, etype: int, left: int, right: int, child: int, start_sec: int, size: int) -> None:
        u = name.encode("utf-16-le") + b"\x00\x00"
        dir_sec[off : off + len(u)] = u
        struct.pack_into("<HBB", dir_sec, off + 0x40, len(u), etype, 1)
        struct.pack_into("<III", dir_sec, off + 0x44, left, right, child)
        struct.pack_into("<II", dir_sec, off + 0x74, start_sec, size)

    _entry(0, "Root Entry", 5, 0xFFFFFFFF, 0xFFFFFFFF, 1, 0xFFFFFFFE, 0)
    _entry(128, "Workbook", 2, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 2, pad_len)
    return bytes(hdr) + fat_sec + bytes(dir_sec) + stream


def test_real_binary_xls_parsing_and_upload(test_env, tmp_path: Path):
    client, _, _ = test_env
    xls_bytes = _build_minimal_biff8_xls([
        ["Invoice No", "Invoice Date", "Supplier", "Currency", "Subtotal", "Tax", "Total"],
        ["INV-XLS-77", "2026-04-12", "Legacy XLS Supplies", "USD", 400.0, 20.0, 420.0],
    ])
    xls_path = tmp_path / "legacy.xls"
    xls_path.write_bytes(xls_bytes)

    sheets = parse_spreadsheet(xls_path, "xls")
    assert len(sheets) == 1
    mapped = map_spreadsheet_to_financial_records(sheets[0])
    assert len(mapped) == 1
    assert mapped[0][0].invoice_number == "INV-XLS-77"
    assert float(mapped[0][0].total) == 420.0

    up = client.post(
        "/api/v1/documents/upload",
        files=[("files", ("legacy.xls", xls_bytes, "application/vnd.ms-excel"))],
    )
    assert up.status_code == 202
    doc_id = up.json()["uploaded"][0]["document_id"]
    detail = client.get(f"/api/v1/documents/{doc_id}").json()
    assert detail["document"]["status"] == "COMPLETED"
    assert detail["financial_records"][0]["invoice_number"] == "INV-XLS-77"


def test_xlsx_hidden_sheets_merged_cells_empty_and_row_limit(tmp_path: Path, monkeypatch):
    import openpyxl
    import pytest
    from app.config import Settings
    from app.universal.spreadsheet import SpreadsheetValidationError

    xlsx_path = tmp_path / "merged_hidden.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "VisibleData"
    ws.append(["Invoice No", "Supplier", "Description", "Quantity", "Unit Price", "Line Total", "Total"])
    ws.append(["INV-M-10", "MergeCo", "Item A", 2, 50.0, 100.0, 250.0])
    ws.append([None, None, "Item B", 3, 50.0, 150.0, 250.0])
    ws.merge_cells("A2:A3")
    ws.merge_cells("B2:B3")
    ws.merge_cells("G2:G3")

    hidden = wb.create_sheet("HiddenAuditSheet")
    hidden.sheet_state = "hidden"
    hidden.append(["Invoice No", "Total"])
    hidden.append(["SECRET-999", 9999.0])
    wb.save(xlsx_path)

    sheets = parse_spreadsheet(xlsx_path, "xlsx")
    assert len(sheets) == 1  # hidden sheet excluded
    assert sheets[0].sheet_name == "VisibleData"
    mapped = map_spreadsheet_to_financial_records(sheets[0])
    assert len(mapped) == 1
    assert mapped[0][0].invoice_number == "INV-M-10"
    assert len(mapped[0][0].line_items) == 2

    empty_xlsx = tmp_path / "empty.xlsx"
    wb_empty = openpyxl.Workbook()
    wb_empty.save(empty_xlsx)
    empty_sheets = parse_spreadsheet(empty_xlsx, "xlsx")
    assert len(empty_sheets) == 1
    assert map_spreadsheet_to_financial_records(empty_sheets[0]) == []

    monkeypatch.setattr(
        "app.config.get_settings",
        lambda: Settings(max_spreadsheet_rows=2),
    )
    with pytest.raises(SpreadsheetValidationError) as exc:
        parse_spreadsheet(xlsx_path, "xlsx")
    assert exc.value.code == "SPREADSHEET_ROW_LIMIT_EXCEEDED"


def test_encrypted_pdf_rejected_cleanly(test_env, tmp_path: Path):
    import pymupdf as fitz
    import pytest
    from app.universal.pdf_extractor import PDFExtractionError, get_pdf_page_count

    enc_path = tmp_path / "encrypted.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Secret Invoice INV-ENC-1 Total: 100.00")
    doc.save(
        str(enc_path),
        encryption=fitz.PDF_ENCRYPT_AES_256,
        owner_pw="owner123",
        user_pw="user123",
    )
    doc.close()

    with pytest.raises(PDFExtractionError) as exc:
        get_pdf_page_count(enc_path)
    assert exc.value.code == "ENCRYPTED_PDF_UNSUPPORTED"

    client, _, _ = test_env
    up = client.post(
        "/api/v1/documents/upload",
        files=[("files", ("encrypted.pdf", enc_path.read_bytes(), "application/pdf"))],
    )
    assert up.status_code == 202
    doc_id = up.json()["uploaded"][0]["document_id"]
    detail = client.get(f"/api/v1/documents/{doc_id}").json()
    assert detail["document"]["status"] == "FAILED"
    assert detail["document"]["error_code"] == "ENCRYPTED_PDF_UNSUPPORTED"

    corrupt_path = tmp_path / "corrupt.pdf"
    corrupt_path.write_bytes(b"%PDF-1.4\nthis_is_corrupted_binary_payload")
    up_bad = client.post(
        "/api/v1/documents/upload",
        files=[("files", ("corrupt.pdf", corrupt_path.read_bytes(), "application/pdf"))],
    )
    assert up_bad.status_code == 202
    bad_id = up_bad.json()["uploaded"][0]["document_id"]
    bad_detail = client.get(f"/api/v1/documents/{bad_id}").json()
    assert bad_detail["document"]["status"] == "FAILED"
    assert bad_detail["document"]["error_code"] in {"CORRUPT_PDF", "EMPTY_PDF"}


def test_multipage_scanned_pdf_and_multiline_pdf_extraction(test_env, tmp_path: Path):
    client, _, _ = test_env

    # Build a 2-page pure scanned (image-only) PDF with 2 pipe-delimited line items on page 2
    p1_img = Image.new("RGB", (900, 360), color="white")
    ImageDraw.Draw(p1_img).text(
        (40, 40),
        "Acme Robotics Ltd\nInvoice Number: INV-SCAN-MULTI-1\nInvoice Date: 2026-04-20\nCurrency: USD",
        fill="black",
    )
    p2_img = Image.new("RGB", (900, 360), color="white")
    ImageDraw.Draw(p2_img).text(
        (40, 40),
        "Servo Arm | 2 | 150.00 | 300.00\nSensor Kit | 1 | 100.00 | 100.00\nSubtotal: 400.00\nTax: 40.00\nTotal: 440.00",
        fill="black",
    )
    p1_path = tmp_path / "p1.png"
    p2_path = tmp_path / "p2.png"
    p1_img.save(p1_path)
    p2_img.save(p2_path)

    scan_pdf_path = tmp_path / "multipage_scan.pdf"
    c = canvas.Canvas(str(scan_pdf_path))
    c.drawImage(str(p1_path), 40, 400, width=500, height=200)
    c.showPage()
    c.drawImage(str(p2_path), 40, 400, width=500, height=200)
    c.showPage()
    c.save()

    pages = list(stream_pdf_pages(scan_pdf_path))
    assert len(pages) == 2
    assert all(p.extraction_route in {"OCR_RAPIDOCR", "OCR_TESSERACT", "PREPROCESS_OCR"} for p in pages)
    assert all(p.status == "COMPLETED" for p in pages)

    # Also verify digital PDF multi-line item extraction + validation end-to-end
    dig_buf = io.BytesIO()
    dc = canvas.Canvas(dig_buf)
    dc.drawString(72, 760, "Horizon Hardware Inc")
    dc.drawString(72, 740, "Invoice Number: INV-MULTI-LINE-2")
    dc.drawString(72, 720, "Invoice Date: 2026-04-21")
    dc.drawString(72, 700, "Currency: USD")
    dc.drawString(72, 660, "Compute Node | 2 | 150.00 | 300.00")
    dc.drawString(72, 640, "Switch Fabric | 1 | 100.00 | 100.00")
    dc.drawString(72, 600, "Subtotal: 400.00")
    dc.drawString(72, 580, "Tax: 40.00")
    dc.drawString(72, 560, "Total: 440.00")
    dc.showPage()
    dc.save()

    up = client.post(
        "/api/v1/documents/upload",
        files=[("files", ("multiline.pdf", dig_buf.getvalue(), "application/pdf"))],
    )
    assert up.status_code == 202
    doc_id = up.json()["uploaded"][0]["document_id"]
    fin_id = client.get(f"/api/v1/documents/{doc_id}").json()["financial_records"][0]["id"]
    fin_detail = client.get(f"/api/v1/financial-records/{fin_id}").json()
    assert len(fin_detail["line_items"]) == 2
    assert fin_detail["record"]["needs_review"] is False
