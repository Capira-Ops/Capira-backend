"""Internal cross-module service interface for Module 5 — Financial Accounting."""

import uuid
from decimal import Decimal
from typing import Protocol


class AccountingInterface(Protocol):
    async def record_journal_entry(
        self,
        *,
        entry_type: str,
        source_reference_id: uuid.UUID,
        source_module: str,
        debit_account: str,
        credit_account: str,
        amount: Decimal,
        currency: str = "USD",
    ) -> uuid.UUID: ...

    async def record_dividend_payment(
        self,
        *,
        corporate_action_id: uuid.UUID,
        payment_instruction_id: uuid.UUID,
        asset_code: str,
        gross_amount: Decimal,
        currency: str = "USD",
        jurisdiction: str = "US",
    ) -> uuid.UUID: ...
