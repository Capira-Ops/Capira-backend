"""Strict Decimal helpers — floats are never used for financial values."""

from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, InvalidOperation

STELLAR_QUANT = Decimal("0.0000001")  # 7 decimal places (1 stroop = 10^-7)
DB_QUANT = Decimal("0.000000000000000001")  # NUMERIC(38, 18)
ZERO = Decimal("0")


def to_decimal(value: Decimal | int | str) -> Decimal:
    """Safely coerce int/str/Decimal to Decimal, explicitly rejecting float."""
    if isinstance(value, float):
        raise TypeError("Floating-point values are prohibited for monetary/token quantities")
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid decimal value: {value!r}") from exc


def quantize_stellar(value: Decimal) -> Decimal:
    return value.quantize(STELLAR_QUANT, rounding=ROUND_DOWN)


def quantize_tax(value: Decimal) -> Decimal:
    return value.quantize(STELLAR_QUANT, rounding=ROUND_HALF_UP)


def format_decimal(value: Decimal) -> str:
    """Normalized string representation without scientific notation."""
    normalized = value.normalize()
    text = format(normalized, "f")
    return "0" if text in ("-0", "-0.0") else text
