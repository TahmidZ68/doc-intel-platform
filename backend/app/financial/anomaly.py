from __future__ import annotations

from decimal import Decimal
import statistics

from app.schemas.common import IssueSeverity
from app.schemas.financial import NormalizedFinancialRecord, ValidationIssueOut


def detect_review_indicators(
    record: NormalizedFinancialRecord,
    supplier_historical_totals: list[Decimal] | None = None,
) -> list[ValidationIssueOut]:
    """Deterministic statistical/rule review indicators (never framed as fraud detection)."""
    indicators: list[ValidationIssueOut] = []

    if record.displayed_subtotal and record.tax_amount and record.displayed_subtotal > Decimal("0"):
        rate = (record.tax_amount / record.displayed_subtotal) * Decimal("100")
        if rate < Decimal("0") or rate > Decimal("35"):
            indicators.append(
                ValidationIssueOut(
                    rule_code="ABNORMAL_TAX_RATE_INDICATOR",
                    severity=IssueSeverity.ANOMALY_INDICATOR,
                    field_name="tax_amount",
                    message=f"Effective tax ratio ({rate:.2f}%) is outside typical 0%-35% review range.",
                )
            )

    if supplier_historical_totals and len(supplier_historical_totals) >= 5 and record.total is not None:
        vals = [float(v) for v in supplier_historical_totals]
        mean = statistics.mean(vals)
        stdev = statistics.pstdev(vals)
        if stdev > 0:
            z = (float(record.total) - mean) / stdev
            if abs(z) >= 3.0:
                indicators.append(
                    ValidationIssueOut(
                        rule_code="SUPPLIER_AMOUNT_OUTLIER_INDICATOR",
                        severity=IssueSeverity.ANOMALY_INDICATOR,
                        field_name="total",
                        message=f"Amount ({record.total}) deviates by z={z:.2f} from {len(vals)} prior invoices for this supplier.",
                    )
                )

    return indicators
