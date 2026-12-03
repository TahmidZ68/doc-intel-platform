from __future__ import annotations

import csv
import hashlib
import io
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path

from charset_normalizer import from_bytes

from app.config import Settings, get_settings

ALLOWED_EXTENSIONS = {"pdf", "jpg", "jpeg", "png", "tiff", "tif", "xlsx", "xls", "csv"}


class IngestionValidationError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass
class ValidatedUpload:
    original_filename: str
    file_ext: str
    mime_type: str
    file_size_bytes: int
    sha256_hash: str
    storage_path: Path
    detected_csv_encoding: str | None = None
    detected_csv_delimiter: str | None = None


def _validate_binary_signature(ext: str, header: bytes, content: bytes, settings: Settings) -> str:
    if ext == "pdf":
        if not header.lstrip().startswith(b"%PDF-"):
            raise IngestionValidationError("INVALID_FILE_SIGNATURE", "File does not have a valid %PDF- header.")
        return "application/pdf"

    if ext in {"jpg", "jpeg"}:
        if not header.startswith(b"\xff\xd8\xff"):
            raise IngestionValidationError("INVALID_FILE_SIGNATURE", "File does not have a valid JPEG signature.")
        return "image/jpeg"

    if ext == "png":
        if not header.startswith(b"\x89PNG\r\n\x1a\n"):
            raise IngestionValidationError("INVALID_FILE_SIGNATURE", "File does not have a valid PNG signature.")
        return "image/png"

    if ext in {"tiff", "tif"}:
        if not (header.startswith(b"II*\x00") or header.startswith(b"MM\x00*")):
            raise IngestionValidationError("INVALID_FILE_SIGNATURE", "File does not have a valid TIFF signature.")
        return "image/tiff"

    if ext == "xls":
        if not header.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            raise IngestionValidationError("INVALID_FILE_SIGNATURE", "File does not have a valid OLE2 XLS signature.")
        return "application/vnd.ms-excel"

    if ext == "xlsx":
        if not header.startswith(b"PK\x03\x04"):
            raise IngestionValidationError("INVALID_FILE_SIGNATURE", "File does not have a valid ZIP/XLSX signature.")
        _validate_xlsx_archive(content, settings)
        return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    raise IngestionValidationError("UNSUPPORTED_EXTENSION", f"Unsupported file extension: .{ext}")


def _validate_xlsx_archive(content: bytes, settings: Settings) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            infos = zf.infolist()
            if len(infos) > settings.max_zip_entries:
                raise IngestionValidationError(
                    "ARCHIVE_ENTRY_LIMIT_EXCEEDED",
                    f"XLSX archive has {len(infos)} entries (max {settings.max_zip_entries}).",
                )
            names = {info.filename for info in infos}
            if "[Content_Types].xml" not in names:
                raise IngestionValidationError("INVALID_XLSX_CONTAINER", "ZIP archive is not a valid XLSX workbook.")
            total_uncompressed = sum(i.file_size for i in infos)
            total_compressed = max(sum(i.compress_size for i in infos), 1)
            max_uncompressed_bytes = settings.max_xlsx_uncompressed_mb * 1024 * 1024
            if total_uncompressed > max_uncompressed_bytes:
                raise IngestionValidationError(
                    "ARCHIVE_SIZE_LIMIT_EXCEEDED",
                    f"XLSX uncompressed size exceeds {settings.max_xlsx_uncompressed_mb} MB limit.",
                )
            ratio = total_uncompressed / total_compressed
            if ratio > settings.max_xlsx_compression_ratio and total_uncompressed > 10 * 1024 * 1024:
                raise IngestionValidationError(
                    "ARCHIVE_RATIO_LIMIT_EXCEEDED",
                    f"XLSX compression ratio {ratio:.1f} exceeds safety limit.",
                )
    except zipfile.BadZipFile as exc:
        raise IngestionValidationError("CORRUPT_ARCHIVE", "XLSX file is corrupted or unreadable as ZIP.") from exc


def validate_csv_content(content: bytes) -> tuple[str, str]:
    """Encoding-first CSV validation (supports UTF-16 with raw NUL bytes safely)."""
    sample = content[:65536]
    if not sample:
        raise IngestionValidationError("EMPTY_FILE", "CSV file is empty.")

    # Decode before inspecting control chars so UTF-16 BOM/NUL bytes do not trigger false positives
    encoding: str | None = None
    decoded_sample: str | None = None

    if sample.startswith(b"\xff\xfe") or sample.startswith(b"\xfe\xff"):
        try:
            decoded_sample = sample.decode("utf-16")
            encoding = "utf-16"
        except UnicodeDecodeError:
            pass
    elif sample.startswith(b"\xef\xbb\xbf"):
        try:
            decoded_sample = sample.decode("utf-8-sig")
            encoding = "utf-8-sig"
        except UnicodeDecodeError:
            pass

    if decoded_sample is None:
        match = from_bytes(sample).best()
        if match is not None:
            encoding = match.encoding
            decoded_sample = str(match)
        else:
            for enc in ("utf-8", "cp1252", "latin-1"):
                try:
                    decoded_sample = sample.decode(enc)
                    encoding = enc
                    break
                except UnicodeDecodeError:
                    continue

    if decoded_sample is None or encoding is None:
        raise IngestionValidationError("INVALID_CSV_ENCODING", "Unable to decode CSV text encoding.")

    # Reject control characters on decoded text rather than raw byte streams
    disallowed = sum(
        1 for ch in decoded_sample if (ord(ch) < 32 and ch not in ("\t", "\r", "\n")) or ord(ch) == 127
    )
    if len(decoded_sample) > 0 and (disallowed / len(decoded_sample)) > 0.02:
        raise IngestionValidationError(
            "INVALID_CSV_CONTENT", "Decoded CSV contains disallowed binary/control characters."
        )

    # Sniff delimiter and verify column count consistency across leading rows
    lines = [ln for ln in decoded_sample.splitlines() if ln.strip()]
    if not lines:
        raise IngestionValidationError("EMPTY_CSV", "CSV contains no non-empty rows.")

    snippet = "\n".join(lines[:20])
    delimiter = ","
    try:
        dialect = csv.Sniffer().sniff(snippet, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        for cand in (",", ";", "\t", "|"):
            if cand in lines[0]:
                delimiter = cand
                break

    reader = csv.reader(io.StringIO("\n".join(lines[:50])), delimiter=delimiter)
    rows = list(reader)
    if not rows or len(rows[0]) == 0:
        raise IngestionValidationError("MALFORMED_CSV_STRUCTURE", "CSV header row is missing or empty.")

    header_cols = len(rows[0])
    if len(rows) > 1 and header_cols > 1:
        inconsistent = sum(1 for r in rows[1:] if r and abs(len(r) - header_cols) > max(2, header_cols // 2))
        if inconsistent > max(2, len(rows[1:]) * 0.5):
            raise IngestionValidationError(
                "MALFORMED_CSV_STRUCTURE", "CSV rows exhibit severe structural column mismatch."
            )

    return encoding, delimiter


def validate_and_store_upload(filename: str, content: bytes, settings: Settings | None = None) -> ValidatedUpload:
    cfg = settings or get_settings()
    clean_name = Path(filename or "unnamed").name
    if "." not in clean_name:
        raise IngestionValidationError("MISSING_EXTENSION", "Uploaded file has no extension.")

    ext = clean_name.rsplit(".", 1)[-1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise IngestionValidationError("UNSUPPORTED_EXTENSION", f"Unsupported file extension: .{ext}")

    size_bytes = len(content)
    if size_bytes == 0:
        raise IngestionValidationError("EMPTY_FILE", "Uploaded file is empty (0 bytes).")

    max_bytes = cfg.max_file_mb * 1024 * 1024
    if size_bytes > max_bytes:
        raise IngestionValidationError("FILE_TOO_LARGE", f"File exceeds {cfg.max_file_mb} MB limit.")

    csv_encoding: str | None = None
    csv_delimiter: str | None = None
    if ext == "csv":
        csv_encoding, csv_delimiter = validate_csv_content(content)
        mime_type = "text/csv"
    else:
        mime_type = _validate_binary_signature(ext, content[:32], content, cfg)

    sha256_hash = hashlib.sha256(content).hexdigest()
    normalized_ext = "tiff" if ext == "tif" else ("jpg" if ext == "jpeg" else ext)
    stored_name = f"{uuid.uuid4()}.{normalized_ext}"
    dest = cfg.storage_path / stored_name
    dest.write_bytes(content)

    return ValidatedUpload(
        original_filename=clean_name,
        file_ext=normalized_ext,
        mime_type=mime_type,
        file_size_bytes=size_bytes,
        sha256_hash=sha256_hash,
        storage_path=dest,
        detected_csv_encoding=csv_encoding,
        detected_csv_delimiter=csv_delimiter,
    )
