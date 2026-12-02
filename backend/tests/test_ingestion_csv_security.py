from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from app.config import Settings
from app.universal.ingestion import IngestionValidationError, validate_and_store_upload, validate_csv_content


def test_utf16_csv_with_nul_bytes_passes_validation(tmp_path: Path):
    csv_text = "invoice_number,supplier_name,total\nINV-001,Acme Corp,1250.00\nINV-002,Beta Ltd,300.50\n"
    utf16_le_bytes = csv_text.encode("utf-16")
    assert b"\x00" in utf16_le_bytes  # Confirm raw NUL bytes exist

    enc, delim = validate_csv_content(utf16_le_bytes)
    assert "utf-16" in enc.lower()
    assert delim == ","

    settings = Settings(storage_dir=str(tmp_path))
    stored = validate_and_store_upload("invoices_utf16.csv", utf16_le_bytes, settings=settings)
    assert stored.file_ext == "csv"
    assert stored.storage_path.exists()


def test_semicolon_latin1_csv_passes_validation():
    csv_text = "invoice_number;supplier_name;total\nINV-10;Café Supply;99,50\n"
    enc, delim = validate_csv_content(csv_text.encode("latin-1"))
    assert delim == ";"
    assert enc


def test_binary_disguised_as_csv_rejected():
    bad_bytes = bytes(range(0, 32)) * 20
    with pytest.raises(IngestionValidationError) as exc:
        validate_csv_content(bad_bytes)
    assert exc.value.code in {"INVALID_CSV_CONTENT", "INVALID_CSV_ENCODING", "MALFORMED_CSV_STRUCTURE"}


def test_spoofed_pdf_magic_bytes_rejected(tmp_path: Path):
    settings = Settings(storage_dir=str(tmp_path))
    with pytest.raises(IngestionValidationError) as exc:
        validate_and_store_upload("fake.pdf", b"This is plain text, not a PDF", settings=settings)
    assert exc.value.code == "INVALID_FILE_SIGNATURE"


def test_xlsx_zip_bomb_entry_limit_rejected(tmp_path: Path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types></Types>")
        for i in range(15):
            zf.writestr(f"xl/entry_{i}.xml", "<x/>")
    settings = Settings(storage_dir=str(tmp_path), max_zip_entries=10)
    with pytest.raises(IngestionValidationError) as exc:
        validate_and_store_upload("bomb.xlsx", buf.getvalue(), settings=settings)
    assert exc.value.code == "ARCHIVE_ENTRY_LIMIT_EXCEEDED"


def test_valid_png_and_tiff_accepted(tmp_path: Path):
    settings = Settings(storage_dir=str(tmp_path))
    img = Image.new("RGB", (60, 40), color="white")
    png_buf = io.BytesIO()
    img.save(png_buf, format="PNG")
    res_png = validate_and_store_upload("scan.png", png_buf.getvalue(), settings=settings)
    assert res_png.mime_type == "image/png"

    tiff_buf = io.BytesIO()
    img.save(tiff_buf, format="TIFF")
    res_tif = validate_and_store_upload("scan.tif", tiff_buf.getvalue(), settings=settings)
    assert res_tif.file_ext == "tiff"


def test_path_traversal_filename_sanitized(tmp_path: Path):
    settings = Settings(storage_dir=str(tmp_path))
    pdf_stub = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF"
    res = validate_and_store_upload("../../etc/passwd/../../invoice.pdf", pdf_stub, settings=settings)
    assert res.original_filename == "invoice.pdf"
    assert res.storage_path.resolve().parent == settings.storage_path.resolve()
    assert res.storage_path.exists()
