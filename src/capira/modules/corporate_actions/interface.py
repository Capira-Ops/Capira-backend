"""Internal cross-module service interface for Module 3 — Corporate Actions."""

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True)
class PaymentBatchItemDTO:
    holder_account_id: str
    holder_balance: Decimal
    pro_rata_amount: Decimal


@dataclass(frozen=True)
class DistributionCalcSummary:
    id: uuid.UUID
    corporate_action_id: uuid.UUID
    asset_id: uuid.UUID
    action_type: str
    payout_currency: str
    total_distributed: Decimal
    rounding_remainder: Decimal
    commitment_hash: str | None
    batches: list[PaymentBatchItemDTO]


class CorporateActionsInterface(Protocol):
    async def get_distribution_summary_by_calc_id(
        self, distribution_calc_id: uuid.UUID
    ) -> DistributionCalcSummary: ...

    async def get_distribution_summary_by_action_id(
        self, corporate_action_id: uuid.UUID
    ) -> DistributionCalcSummary: ...

    async def mark_corporate_action_paid(self, corporate_action_id: uuid.UUID) -> None: ...
