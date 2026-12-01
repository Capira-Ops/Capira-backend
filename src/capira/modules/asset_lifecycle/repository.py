"""Repository layer for Module 1 — Asset Lifecycle & Minting Controller."""

import uuid

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from capira.modules.asset_lifecycle.models import (
    AssetConfigVersion,
    AuthorizationStateChange,
    ClawbackApproval,
    ClawbackEvent,
    SupplyLedgerEntry,
    TokenizedAsset,
)


class AssetLifecycleRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_asset_by_id(self, asset_id: uuid.UUID) -> TokenizedAsset | None:
        stmt = (
            select(TokenizedAsset)
            .options(selectinload(TokenizedAsset.config_versions))
            .where(TokenizedAsset.id == asset_id)
        )
        return await self.session.scalar(stmt)

    async def get_asset_by_code(self, asset_code: str) -> TokenizedAsset | None:
        stmt = (
            select(TokenizedAsset)
            .options(selectinload(TokenizedAsset.config_versions))
            .where(TokenizedAsset.asset_code == asset_code)
        )
        return await self.session.scalar(stmt)

    async def list_assets(self) -> list[TokenizedAsset]:
        stmt = (
            select(TokenizedAsset)
            .options(selectinload(TokenizedAsset.config_versions))
            .order_by(desc(TokenizedAsset.created_at))
        )
        return list((await self.session.scalars(stmt)).all())

    async def add_asset(self, asset: TokenizedAsset) -> TokenizedAsset:
        self.session.add(asset)
        await self.session.flush()
        return asset

    async def add_config_version(self, config: AssetConfigVersion) -> AssetConfigVersion:
        self.session.add(config)
        await self.session.flush()
        return config

    async def get_latest_config(self, asset_id: uuid.UUID) -> AssetConfigVersion | None:
        stmt = (
            select(AssetConfigVersion)
            .where(AssetConfigVersion.asset_id == asset_id)
            .order_by(desc(AssetConfigVersion.version_number))
            .limit(1)
        )
        return await self.session.scalar(stmt)

    async def add_state_change(self, change: AuthorizationStateChange) -> AuthorizationStateChange:
        self.session.add(change)
        await self.session.flush()
        return change

    async def list_state_changes(self, asset_id: uuid.UUID) -> list[AuthorizationStateChange]:
        stmt = (
            select(AuthorizationStateChange)
            .where(AuthorizationStateChange.asset_id == asset_id)
            .order_by(desc(AuthorizationStateChange.created_at))
        )
        return list((await self.session.scalars(stmt)).all())

    async def add_supply_entry(self, entry: SupplyLedgerEntry) -> SupplyLedgerEntry:
        self.session.add(entry)
        await self.session.flush()
        return entry

    async def get_supply_entry(
        self, asset_id: uuid.UUID, entry_id: uuid.UUID
    ) -> SupplyLedgerEntry | None:
        stmt = select(SupplyLedgerEntry).where(
            SupplyLedgerEntry.asset_id == asset_id, SupplyLedgerEntry.id == entry_id
        )
        return await self.session.scalar(stmt)

    async def list_supply_entries(self, asset_id: uuid.UUID) -> list[SupplyLedgerEntry]:
        stmt = (
            select(SupplyLedgerEntry)
            .where(SupplyLedgerEntry.asset_id == asset_id)
            .order_by(desc(SupplyLedgerEntry.created_at))
        )
        return list((await self.session.scalars(stmt)).all())

    async def add_clawback_event(self, event: ClawbackEvent) -> ClawbackEvent:
        self.session.add(event)
        await self.session.flush()
        return event

    async def get_clawback_event(
        self, asset_id: uuid.UUID, event_id: uuid.UUID
    ) -> ClawbackEvent | None:
        stmt = (
            select(ClawbackEvent)
            .options(selectinload(ClawbackEvent.approvals))
            .where(ClawbackEvent.asset_id == asset_id, ClawbackEvent.id == event_id)
        )
        return await self.session.scalar(stmt)

    async def list_clawback_events(self, asset_id: uuid.UUID | None = None) -> list[ClawbackEvent]:
        stmt = (
            select(ClawbackEvent)
            .options(selectinload(ClawbackEvent.approvals))
            .order_by(desc(ClawbackEvent.created_at))
        )
        if asset_id is not None:
            stmt = stmt.where(ClawbackEvent.asset_id == asset_id)
        return list((await self.session.scalars(stmt)).all())

    async def add_clawback_approval(self, approval: ClawbackApproval) -> ClawbackApproval:
        self.session.add(approval)
        await self.session.flush()
        return approval

    async def get_clawback_approval(
        self, clawback_event_id: uuid.UUID, approver_id: uuid.UUID
    ) -> ClawbackApproval | None:
        stmt = select(ClawbackApproval).where(
            ClawbackApproval.clawback_event_id == clawback_event_id,
            ClawbackApproval.approver_id == approver_id,
        )
        return await self.session.scalar(stmt)
