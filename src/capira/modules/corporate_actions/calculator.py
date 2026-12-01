"""Deterministic fractional distribution math and Soroban commitment hashing.

Strictly implements Technical PRD Section 5.4 & Section 9:
- Zero floating-point arithmetic anywhere (pure Decimal)
- Excludes zero-balance holders before calculation loop
- Deterministic sorting by holder_account_id
- Exact conservation: sum(payments) + remainder == target_amount
"""

import hashlib
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal

STELLAR_STEP = Decimal("0.0000001")
ZERO = Decimal("0")


@dataclass(frozen=True)
class HolderBalanceInput:
    account_id: str
    balance: Decimal


@dataclass(frozen=True)
class CalculatedPayment:
    holder_account_id: str
    holder_balance: Decimal
    pro_rata_amount: Decimal


@dataclass(frozen=True)
class DistributionResult:
    payments: list[CalculatedPayment]
    target_amount: Decimal
    total_distributed: Decimal
    remainder: Decimal


def calculate_distribution(
    declared_amount: Decimal,
    holder_balances: list[HolderBalanceInput],
    total_supply: Decimal | None = None,
    fx_rate: Decimal | None = None,
) -> DistributionResult:
    """Compute exact, deterministic pro-rata payouts with ROUND_DOWN to 7 decimal places."""
    if isinstance(declared_amount, float) or isinstance(fx_rate, float):
        raise TypeError("Floats are prohibited in calculate_distribution()")
    if declared_amount <= ZERO:
        raise ValueError("declared_amount must be strictly positive")
    if fx_rate is not None and fx_rate <= ZERO:
        raise ValueError("fx_rate must be strictly positive when provided")

    # Exclude zero- or negative-balance holders BEFORE the loop (Tech PRD Section 5.4)
    eligible_holders = [h for h in holder_balances if h.balance > ZERO]
    if not eligible_holders:
        raise ValueError("Cannot calculate distribution with zero eligible holders")

    computed_supply = sum((h.balance for h in eligible_holders), ZERO)
    effective_supply = total_supply if (total_supply is not None and total_supply > ZERO) else computed_supply
    if effective_supply <= ZERO:
        raise ValueError("total_supply must be strictly positive")

    target_amount = (declared_amount * fx_rate) if fx_rate is not None else declared_amount
    payments: list[CalculatedPayment] = []
    running_total = ZERO

    for holder in sorted(eligible_holders, key=lambda h: h.account_id):
        pro_rata_share = (holder.balance / effective_supply) * target_amount
        rounded_amount = pro_rata_share.quantize(STELLAR_STEP, rounding=ROUND_DOWN)
        payments.append(
            CalculatedPayment(
                holder_account_id=holder.account_id,
                holder_balance=holder.balance,
                pro_rata_amount=rounded_amount,
            )
        )
        running_total += rounded_amount

    remainder = target_amount - running_total
    return DistributionResult(
        payments=payments,
        target_amount=target_amount,
        total_distributed=running_total,
        remainder=remainder,
    )


def build_commitment_hash(payments: list[CalculatedPayment]) -> bytes:
    """SHA-256 commitment hash matching Technical PRD Section 9."""
    sorted_payments = sorted(payments, key=lambda p: p.holder_account_id)
    serialized = b"".join(
        f"{p.holder_account_id}:{p.pro_rata_amount}".encode("utf-8") for p in sorted_payments
    )
    return hashlib.sha256(serialized).digest()
