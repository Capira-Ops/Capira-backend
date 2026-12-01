"""Internal cross-module service interface for Module 2 — Compliance & Ledger Guard."""

import uuid
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class WalletComplianceCheck:
    wallet_account_id: str
    asset_id: uuid.UUID
    is_authorized: bool
    status: str
    jurisdiction: str
    restriction_reason: str | None = None


class ComplianceInterface(Protocol):
    async def check_wallet_authorization(
        self, *, wallet_account_id: str, asset_id: uuid.UUID
    ) -> WalletComplianceCheck: ...

    async def handle_disbursement_escalation(
        self, *, wallet_account_id: str, asset_id: uuid.UUID, reason: str
    ) -> None: ...
