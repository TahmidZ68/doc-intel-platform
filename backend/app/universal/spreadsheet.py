from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from app.schemas.universal import PageContent
from app.universal.ingestion import validate_csv_content
from app.universal.language import detect_script_and_language, normalize_unicode_text

COLUMN_ALIASES: dict[str, set[str]] = {
    "invoice_number": {
        "invoice_number", "invoice_no", "inv_no", "inv_number", "invoice #", "invoice#",
        "bill_no", "bill_number", "document_no", "doc_no", "চালান নং", "رقم الفاتورة", "发票号",
    },
    "invoice_date": {"invoice_date", "date", "inv_date", "bill_date", "issue_date", "তারিখ", "تاريخ الفاتورة", "开票日期"},
    "supplier_name": {"supplier_name", "supplier", "vendor", "vendor_name", "seller", "merchant", "সরবরাহকারী", "المورد", "供应商"},
    "customer_name": {"customer_name", "customer", "client", "buyer", "bill_to", "গ্রাহক", "العميل", "客户"},
    "currency": {"currency", "curr", "ccy", "মুদ্রা", "العملة", "币种"},
    "displayed_subtotal": {"subtotal", "sub_total", "displayed_subtotal", "net_amount", "amount_before_tax", "小计"},
    "invoice_discount_amount": {"discount", "discount_amount", "invoice_discount"},
    "shipping_amount": {"shipping", "shipping_amount", "freight", "delivery_fee"},
    "additional_fees": {"fees", "additional_fees", "service_fee", "handling_fee", "surcharge"},
    "credit_or_adjustment": {"credit", "adjustment", "credit_or_adjustment"},
    "tax_amount": {"tax", "tax_amount", "vat", "gst", "sales_tax", "ভ্যাট", "الضريبة", "税额"},
    "total": {"total", "total_amount", "grand_total", "amount_due", "invoice_total", "মোট", "الإجمالي", "总计"},
    "description": {"description", "item", "item_description", "product", "service", "line_description"},
    "quantity": {"quantity", "qty", "units", "count"},
    "unit_price": {"unit_price", "price", "rate", "unit_cost"},
    "line_total": {"line_total", "amount", "line_amount", "extended_price", "item_total"},
}


@dataclass
class ParsedSheet:
    sheet_name: str
    headers: list[str]
    column_mapping: dict[str, str]
    rows: list[dict[str, Any]]  # each includes __row_index__ (1-based Excel row)
    page_content: PageContent


def _normalize_col_key(name: str) -> str:
    return re.sub(r"\s+", "_", str(name).strip().lower()).strip("_")


def _detect_header_row(df_raw: pd.DataFrame) -> int:
    best_idx = 0
    best_score = -1
    max_scan = min(len(df_raw), 15)
    for i in range(max_scan):
        row = df_raw.iloc[i]
        non_null = [str(v).strip() for v in row.tolist() if pd.notna(v) and str(v).strip() != ""]
        if not non_null:
            continue
        alpha_cells = sum(1 for v in non_null if any(ch.isalpha() for ch in v))
        alias_hits = sum(
            1 for v in non_null if any(_normalize_col_key(v) in aliases or v.strip().lower() in aliases for aliases in COLUMN_ALIASES.values())
        )
        score = alpha_cells + alias_hits * 3
        if score > best_score:
            best_score = score
            best_idx = i
    return best_idx


def _map_columns(headers: list[str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for h in headers:
        norm = _normalize_col_key(h)
        raw_low = str(h).strip().lower()
        for canonical, aliases in COLUMN_ALIASES.items():
            if norm in aliases or raw_low in aliases:
                mapping[h] = canonical
                break
    return mapping


def _dataframe_to_parsed_sheet(sheet_name: str, sheet_idx: int, df_raw: pd.DataFrame) -> ParsedSheet:
    if df_raw.empty:
        return ParsedSheet(
            sheet_name=sheet_name,
            headers=[],
            column_mapping={},
            rows=[],
            page_content=PageContent(
                page_index=sheet_idx,
                page_or_sheet_ref=sheet_name,
                extraction_route="SPREADSHEET",
                ocr_confidence=1.0,
                raw_text="",
                normalized_text="",
                status="COMPLETED",
            ),
        )

    hdr_idx = _detect_header_row(df_raw)
    raw_headers = [
        str(v).strip() if pd.notna(v) and str(v).strip() else f"col_{j}"
        for j, v in enumerate(df_raw.iloc[hdr_idx].tolist())
    ]
    data_df = df_raw.iloc[hdr_idx + 1 :].copy()
    data_df.columns = raw_headers

    rows_out: list[dict[str, Any]] = []
    text_lines: list[str] = [" | ".join(raw_headers)]
    for offset, (_, row) in enumerate(data_df.iterrows()):
        vals = {col: (None if pd.isna(row[col]) else row[col]) for col in raw_headers}
        if all(v is None or str(v).strip() == "" for v in vals.values()):
            continue
        excel_row_num = hdr_idx + 2 + offset  # 1-based spreadsheet row
        vals["__row_index__"] = excel_row_num
        rows_out.append(vals)
        text_lines.append(f"row_{excel_row_num}: " + " | ".join("" if vals[c] is None else str(vals[c]) for c in raw_headers))

    raw_text = "\n".join(text_lines)
    norm_text = normalize_unicode_text(raw_text)
    lang_res = detect_script_and_language(norm_text)
    col_map = _map_columns(raw_headers)

    return ParsedSheet(
        sheet_name=sheet_name,
        headers=raw_headers,
        column_mapping=col_map,
        rows=rows_out,
        page_content=PageContent(
            page_index=sheet_idx,
            page_or_sheet_ref=sheet_name,
            extraction_route="SPREADSHEET",
            ocr_engine=None,
            ocr_confidence=1.0,
            detected_script=lang_res.detected_script,
            detected_language=lang_res.detected_language,
            language_confidence=lang_res.language_confidence,
            raw_text=raw_text,
            normalized_text=norm_text,
            status="COMPLETED",
        ),
    )


def parse_spreadsheet(file_path: Path, file_ext: str) -> list[ParsedSheet]:
    ext = file_ext.lower()
    if ext == "csv":
        content = file_path.read_bytes()
        encoding, delimiter = validate_csv_content(content)
        df = pd.read_csv(
            file_path,
            encoding=encoding,
            sep=delimiter,
            header=None,
            dtype=object,
            keep_default_na=True,
        )
        return [_dataframe_to_parsed_sheet("csv", 0, df)]

    if ext in {"xlsx", "xls"}:
        engine = "openpyxl" if ext == "xlsx" else "xlrd"
        xl = pd.ExcelFile(file_path, engine=engine)
        sheets: list[ParsedSheet] = []
        for idx, name in enumerate(xl.sheet_names):
            df = pd.read_excel(xl, sheet_name=name, header=None, dtype=object)
            sheets.append(_dataframe_to_parsed_sheet(str(name), idx, df))
        return sheets

    raise ValueError(f"Unsupported spreadsheet extension: {file_ext}")
