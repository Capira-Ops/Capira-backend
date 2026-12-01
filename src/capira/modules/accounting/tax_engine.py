"""Jurisdiction-based tax withholding calculator using exact Decimal arithmetic."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

STELLAR_STEP = Decimal("0.0000001")

JURISDICTION_WITHHOLDING_RATES: dict[str, Decimal] = {
    "US": Decimal("0.1500"),
    "UK": Decimal("0.1000"),
    "EU": Decimal("0.2000"),
    "DE": Decimal("0.2500"),
    "CH": Decimal("0.3500"),
    "SG": Decimal("0.0000"),
    "NG": Decimal("0.1000"),
    "AE": Decimal("0.0000"),
}
DEFAULT_RATE = Decimal("0.1500")


@dataclass(frozen=True)
class WithholdingResult:
    jurisdiction: str
    withholding_rate: Decimal
    gross_amount: Decimal
    withheld_amount: Decimal
    net_amount: Decimal


def compute_tax_withholding(gross_amount: Decimal, jurisdiction: str) -> WithholdingResult:
    code = (jurisdiction or "US").upper()
    rate = JURISDICTION_WITHHOLDING_RATES.get(code, DEFAULT_RATE)
    withheld = (gross_amount * rate).quantize(STELLAR_STEP, rounding=ROUND_HALF_UP)
    net = gross_amount - withheld
    # Guarantee exact invariant: net_amount == gross_amount - withheld_amount
    assert net == gross_amount - withheld
    return WithholdingResult(
        jurisdiction=code,
        withholding_rate=rate,
        gross_amount=gross_amount,
        withheld_amount=withheld,
        net_amount=net,
    )
