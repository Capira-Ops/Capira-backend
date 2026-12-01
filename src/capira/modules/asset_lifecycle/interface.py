"""Internal cross-module service interface for Module 1.

Other modules MUST use this interface instead of querying asset_lifecycle tables directly.
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True)
class AssetSummary:
    id: uuid.UUID
    asset_code: str
    issuer_account_id: str
    instrument_type: str
    supply_cap: Decimal
    current_supply: Decimal
    status: str


class AssetLifecycleInterface(Protocol):
    async def get_asset_summary(self, asset_id: uuid.UUID) -> AssetSummary: ...

    async def freeze_asset_from_compliance(
        self, *, asset_id: uuid.UUID, reason: str
    ) -> AssetSummary: ...
