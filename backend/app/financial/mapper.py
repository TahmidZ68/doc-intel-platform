from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.schemas.common import (
    ComponentPresence,
    EvidenceItem,
    ExtractionMethod,
    MissingReason,
    VerificationStatus,
)
from app.schemas.financial import ExtractedInvoiceLLM, NormalizedFinancialRecord, NormalizedLineItem
from app.universal.language import normalize_digits_only, normalize_unicode_text
from app.universal.spreadsheet import ParsedSheet

CURRENCY_DECIMALS: dict[str, int] = {
    "JPY": 0, "KRW": 0, "VND": 0,
    "KWD": 3, "BHD": 3, "OMR": 3, "JOD": 3, "TND": 3,
}

_CURRENCY_MAP: dict[str, str] = {
    "usd": "USD", "us$": "USD", "eur": "EUR", "€": "EUR", "gbp": "GBP", "£": "GBP",
    "bdt": "BDT", "৳": "BDT", "tk": "BDT", "taka": "BDT",
    "sar": "SAR", "ر.س": "SAR", "aed": "AED", "د.إ": "AED",
    "cny": "CNY", "rmb": "CNY", "元": "CNY", "jpy": "JPY", "inr": "INR", "₹": "INR",
    "cad": "CAD", "aud": "AUD", "kwd": "KWD", "bhd": "BHD",
}

_LEGAL_SUFFIX_RE = re.compile(
    r"\b(?:ltd|limited|llc|inc|incorporated|corp|corporation|pvt|pte|gmbh|co|company|plc)\b\.?",
    re.IGNORECASE,
)


def get_currency_scale(currency: str | None) -> int:
    if not currency:
        return 2
    return CURRENCY_DECIMALS.get(currency.upper(), 2)


def get_currency_quantum(currency: str | None) -> Decimal:
    scale = get_currency_scale(currency)
    return Decimal("1") if scale == 0 else Decimal(f"1e-{scale}")


def parse_decimal(val: Any) -> Decimal | None:
    if val is None:
        return None
    if isinstance(val, Decimal):
        return val
    if isinstance(val, (int, float)):
        return Decimal(str(val))
    s = normalize_digits_only(str(val)).strip()
    if not s:
        return None
    # Handle accounting parentheses e.g. (120.50) -> -120.50
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg = True
        s = s[1:-1]
    s = re.sub(r"[^\d.,\-]", "", s)
    if not s or s == "-":
        return None
    # Handle European comma decimal e.g. 1.250,50 vs US 1,250.50
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        if len(parts) == 2 and len(parts[1]) in {1, 2, 3} and len(parts[0]) <= 3 and "." not in s:
            # Ambiguous single comma: treat 2 digits after comma as decimal separator
            if len(parts[1]) == 2:
                s = s.replace(",", ".")
            else:
                s = s.replace(",", "")
        else:
            s = s.replace(",", "")
    try:
        dec = Decimal(s)
        return -dec if neg else dec
    except InvalidOperation:
        return None


def parse_invoice_date(val: Any) -> date | None:
    if val is None:
        return None
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, datetime):
        return val.date()
    s = normalize_digits_only(str(val)).strip()
    if not s:
        return None
    formats = [
        "%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y", "%d/%m/%Y", "%m-%d-%Y", "%m/%d/%Y",
        "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%d-%b-%Y",
    ]
    for fmt in formats:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def normalize_currency(val: str | None) -> str | None:
    if not val:
        return None
    s = normalize_unicode_text(str(val)).strip()
    low = s.lower()
    if low in _CURRENCY_MAP:
        return _CURRENCY_MAP[low]
    if s == "$":
        return "USD"
    if s == "¥":
        return "CNY"
    if re.fullmatch(r"[A-Za-z]{3}", s):
        return s.upper()
    return s.upper()[:16]


def normalize_invoice_number(val: str | None) -> str | None:
    if not val:
        return None
    s = normalize_digits_only(str(val)).upper()
    cleaned = re.sub(r"[^A-Z0-9]", "", s)
    return cleaned or None


def normalize_entity_name(val: str | None) -> str | None:
    if not val:
        return None
    s = normalize_unicode_text(str(val), normalize_digits=True).lower()
    s = _LEGAL_SUFFIX_RE.sub("", s)
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s or None


def _derive_component_states(extracted: ExtractedInvoiceLLM, parsed_vals: dict[str, Decimal | None]) -> dict[str, ComponentPresence]:
    states: dict[str, ComponentPresence] = {}
    monetary_fields = [
        "displayed_subtotal",
        "net_subtotal",
        "invoice_discount_amount",
        "shipping_amount",
        "additional_fees",
        "credit_or_adjustment",
        "tax_amount",
        "total",
    ]
    for f in monetary_fields:
        raw_val = getattr(extracted, f, None)
        dec_val = parsed_vals.get(f)
        explicit_state = extracted.component_presence.get(f)
        if f in extracted.uncertain_fields:
            states[f] = ComponentPresence.UNCERTAIN
        elif raw_val is None or str(raw_val).strip() == "":
            states[f] = explicit_state if explicit_state == ComponentPresence.UNCERTAIN else ComponentPresence.NOT_PRESENT
        elif dec_val is None:
            states[f] = ComponentPresence.UNCERTAIN
        elif dec_val == Decimal("0"):
            states[f] = ComponentPresence.ZERO_CONFIRMED
        else:
            states[f] = ComponentPresence.VALUE_EXTRACTED
    return states


def map_llm_invoice_to_normalized(extracted: ExtractedInvoiceLLM, source_location: str) -> NormalizedFinancialRecord:
    parsed_vals = {
        "displayed_subtotal": parse_decimal(extracted.displayed_subtotal),
        "net_subtotal": parse_decimal(extracted.net_subtotal),
        "invoice_discount_amount": parse_decimal(extracted.invoice_discount_amount),
        "shipping_amount": parse_decimal(extracted.shipping_amount),
        "additional_fees": parse_decimal(extracted.additional_fees),
        "credit_or_adjustment": parse_decimal(extracted.credit_or_adjustment),
        "tax_amount": parse_decimal(extracted.tax_amount),
        "total": parse_decimal(extracted.total),
    }

    line_items: list[NormalizedLineItem] = []
    for idx, li in enumerate(extracted.line_items):
        line_items.append(
            NormalizedLineItem(
                line_index=idx,
                description=li.description,
                quantity=parse_decimal(li.quantity),
                unit_price=parse_decimal(li.unit_price),
                line_discount_amount=parse_decimal(li.line_discount_amount),
                tax_amount=parse_decimal(li.tax_amount),
                line_total=parse_decimal(li.line_total),
            )
        )

    return NormalizedFinancialRecord(
        record_subtype=extracted.record_subtype,
        source_location=source_location,
        invoice_number=extracted.invoice_number.strip() if extracted.invoice_number else None,
        normalized_invoice_number=normalize_invoice_number(extracted.invoice_number),
        invoice_date=parse_invoice_date(extracted.invoice_date),
        supplier_name=extracted.supplier_name.strip() if extracted.supplier_name else None,
        normalized_supplier=normalize_entity_name(extracted.supplier_name),
        customer_name=extracted.customer_name.strip() if extracted.customer_name else None,
        currency=normalize_currency(extracted.currency),
        displayed_subtotal=parsed_vals["displayed_subtotal"],
        net_subtotal=parsed_vals["net_subtotal"],
        invoice_discount_amount=parsed_vals["invoice_discount_amount"],
        shipping_amount=parsed_vals["shipping_amount"],
        additional_fees=parsed_vals["additional_fees"],
        credit_or_adjustment=parsed_vals["credit_or_adjustment"],
        tax_amount=parsed_vals["tax_amount"],
        tax_mode=extracted.tax_mode,
        line_tax_mode=extracted.line_tax_mode,
        total=parsed_vals["total"],
        is_credit_note=extracted.is_credit_note,
        component_states=_derive_component_states(extracted, parsed_vals),
        line_items=line_items,
    )


def map_spreadsheet_to_financial_records(
    sheet: ParsedSheet, parser_version: str = "pandas_openpyxl_xlrd_v1"
) -> list[tuple[NormalizedFinancialRecord, list[EvidenceItem]]]:
    """Convert spreadsheet rows (grouped by invoice_number when line items exist) into canonical records + evidence."""
    if not sheet.rows or not sheet.column_mapping:
        return []

    inv_to_canon = {canon: hdr for hdr, canon in sheet.column_mapping.items()}
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for row in sheet.rows:
        inv_hdr = inv_to_canon.get("invoice_number")
        inv_val = str(row.get(inv_hdr)).strip() if inv_hdr and row.get(inv_hdr) is not None else ""
        key = normalize_invoice_number(inv_val) or f"__row_{row['__row_index__']}"
        grouped[key].append(row)

    results: list[tuple[NormalizedFinancialRecord, list[EvidenceItem]]] = []
    for _, rows in grouped.items():
        first = rows[0]
        row_nums = [r["__row_index__"] for r in rows]
        loc = (
            f"{sheet.sheet_name}:row_{row_nums[0]}"
            if len(row_nums) == 1
            else f"{sheet.sheet_name}:rows_{row_nums[0]}-{row_nums[-1]}"
        )

        def _get_raw(canon_field: str) -> Any:
            hdr = inv_to_canon.get(canon_field)
            if not hdr:
                return None
            return first.get(hdr)

        inv_no_raw = _get_raw("invoice_number")
        date_raw = _get_raw("invoice_date")
        sup_raw = _get_raw("supplier_name")
        cust_raw = _get_raw("customer_name")
        curr_raw = _get_raw("currency")

        parsed_vals: dict[str, Decimal | None] = {}
        raw_strs: dict[str, str | None] = {}
        states: dict[str, ComponentPresence] = {}
        for f in [
            "displayed_subtotal", "net_subtotal", "invoice_discount_amount",
            "shipping_amount", "additional_fees", "credit_or_adjustment", "tax_amount", "total",
        ]:
            rv = _get_raw(f)
            raw_strs[f] = str(rv).strip() if rv is not None and str(rv).strip() != "" else None
            dv = parse_decimal(rv)
            parsed_vals[f] = dv
            if raw_strs[f] is None:
                states[f] = ComponentPresence.NOT_PRESENT
            elif dv is None:
                states[f] = ComponentPresence.UNCERTAIN
            elif dv == Decimal("0"):
                states[f] = ComponentPresence.ZERO_CONFIRMED
            else:
                states[f] = ComponentPresence.VALUE_EXTRACTED

        line_items: list[NormalizedLineItem] = []
        has_line_cols = any(k in inv_to_canon for k in ("description", "quantity", "unit_price", "line_total"))
        if has_line_cols:
            for idx, r in enumerate(rows):
                desc = r.get(inv_to_canon["description"]) if "description" in inv_to_canon else None
                qty = parse_decimal(r.get(inv_to_canon["quantity"])) if "quantity" in inv_to_canon else None
                up = parse_decimal(r.get(inv_to_canon["unit_price"])) if "unit_price" in inv_to_canon else None
                lt = parse_decimal(r.get(inv_to_canon["line_total"])) if "line_total" in inv_to_canon else None
                if any(x is not None for x in (desc, qty, up, lt)):
                    line_items.append(
                        NormalizedLineItem(
                            line_index=idx,
                            description=str(desc).strip() if desc is not None else None,
                            quantity=qty,
                            unit_price=up,
                            line_total=lt,
                        )
                    )

        norm_curr = normalize_currency(str(curr_raw) if curr_raw is not None else None)
        record = NormalizedFinancialRecord(
            record_subtype="INVOICE",
            source_location=loc,
            invoice_number=str(inv_no_raw).strip() if inv_no_raw is not None else None,
            normalized_invoice_number=normalize_invoice_number(str(inv_no_raw) if inv_no_raw is not None else None),
            invoice_date=parse_invoice_date(date_raw),
            supplier_name=str(sup_raw).strip() if sup_raw is not None else None,
            normalized_supplier=normalize_entity_name(str(sup_raw) if sup_raw is not None else None),
            customer_name=str(cust_raw).strip() if cust_raw is not None else None,
            currency=norm_curr,
            displayed_subtotal=parsed_vals["displayed_subtotal"],
            net_subtotal=parsed_vals["net_subtotal"],
            invoice_discount_amount=parsed_vals["invoice_discount_amount"],
            shipping_amount=parsed_vals["shipping_amount"],
            additional_fees=parsed_vals["additional_fees"],
            credit_or_adjustment=parsed_vals["credit_or_adjustment"],
            tax_amount=parsed_vals["tax_amount"],
            total=parsed_vals["total"],
            component_states=states,
            line_items=line_items,
        )

        # Build field-level deterministic evidence for spreadsheet cells
        ev_items: list[EvidenceItem] = []
        scalar_map = {
            "invoice_number": (inv_no_raw, record.invoice_number),
            "invoice_date": (date_raw, record.invoice_date.isoformat() if record.invoice_date else None),
            "supplier_name": (sup_raw, record.supplier_name),
            "customer_name": (cust_raw, record.customer_name),
            "currency": (curr_raw, record.currency),
            **{f: (raw_strs[f], str(parsed_vals[f]) if parsed_vals[f] is not None else None) for f in parsed_vals},
        }
        for fp, (raw_v, norm_v) in scalar_map.items():
            if raw_v is None or str(raw_v).strip() == "":
                ev_items.append(
                    EvidenceItem(
                        field_path=fp,
                        original_text=None,
                        normalized_value=None,
                        missing_reason=MissingReason.NOT_PRESENT_IN_SOURCE,
                        page_or_sheet_ref=sheet.sheet_name,
                        row_index=row_nums[0],
                        extraction_method=ExtractionMethod.SPREADSHEET_DETERMINISTIC,
                        model_or_parser_version=parser_version,
                        verification_status=VerificationStatus.MISSING,
                    )
                )
            else:
                ev_items.append(
                    EvidenceItem(
                        field_path=fp,
                        original_text=str(raw_v),
                        normalized_value=norm_v,
                        page_or_sheet_ref=sheet.sheet_name,
                        row_index=row_nums[0],
                        extraction_method=ExtractionMethod.SPREADSHEET_DETERMINISTIC,
                        model_or_parser_version=parser_version,
                        verification_status=VerificationStatus.GROUNDED_EXACT,
                    )
                )
        results.append((record, ev_items))

    return results
