"""Internal cross-module interfaces for Module 4 — Disbursement & Queueing Pipeline."""

import uuid
from decimal import Decimal
from typing import Protocol


class DisbursementTriggerInterface(Protocol):
    async def create_disbursement_run_from_calc(
        self, distribution_calc_id: uuid.UUID
    ) -> uuid.UUID: ...


class DisbursementQueryInterface(Protocol):
    async def sum_confirmed_payments_for_action(
        self, corporate_action_id: uuid.UUID
    ) -> Decimal: ...
