"""Repository layer for Module 2 — Compliance & Ledger Guard."""

import uuid

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from capira.modules.compliance.models import (
    ComplianceDriftEvent,
    ComplianceProvider,
    OnChainAuthorizationRecord,
    WalletApprovalState,
)


class ComplianceRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add_provider(self, provider: ComplianceProvider) -> ComplianceProvider:
        self.session.add(provider)
        await self.session.flush()
        return provider

    async def get_provider(self, provider_id: uuid.UUID) -> ComplianceProvider | None:
        return await self.session.scalar(
            select(ComplianceProvider).where(ComplianceProvider.id == provider_id)
        )

    async def list_providers(self) -> list[ComplianceProvider]:
        stmt = select(ComplianceProvider).order_by(desc(ComplianceProvider.created_at))
        return list((await self.session.scalars(stmt)).all())

    async def get_wallet_approval(
        self, wallet_account_id: str, asset_id: uuid.UUID
    ) -> WalletApprovalState | None:
        stmt = (
            select(WalletApprovalState)
            .options(selectinload(WalletApprovalState.auth_records))
            .where(
                WalletApprovalState.wallet_account_id == wallet_account_id,
                WalletApprovalState.asset_id == asset_id,
            )
        )
        return await self.session.scalar(stmt)

    async def get_wallet_approval_by_id(
        self, approval_id: uuid.UUID
    ) -> WalletApprovalState | None:
        stmt = (
            select(WalletApprovalState)
            .options(selectinload(WalletApprovalState.auth_records))
            .where(WalletApprovalState.id == approval_id)
        )
        return await self.session.scalar(stmt)

    async def list_wallet_approvals(
        self, *, asset_id: uuid.UUID | None = None, status: str | None = None
    ) -> list[WalletApprovalState]:
        stmt = select(WalletApprovalState).order_by(desc(WalletApprovalState.updated_at))
        if asset_id is not None:
            stmt = stmt.where(WalletApprovalState.asset_id == asset_id)
        if status is not None:
            stmt = stmt.where(WalletApprovalState.status == status)
        return list((await self.session.scalars(stmt)).all())

    async def count_restricted_for_asset(self, asset_id: uuid.UUID) -> int:
        stmt = select(func.count(WalletApprovalState.id)).where(
            WalletApprovalState.asset_id == asset_id,
            WalletApprovalState.status == "restricted",
        )
        return int((await self.session.scalar(stmt)) or 0)

    async def add_wallet_approval(self, state: WalletApprovalState) -> WalletApprovalState:
        self.session.add(state)
        await self.session.flush()
        return state

    async def add_auth_record(
        self, record: OnChainAuthorizationRecord
    ) -> OnChainAuthorizationRecord:
        self.session.add(record)
        await self.session.flush()
        return record

    async def list_auth_records(
        self, *, wallet_account_id: str | None = None
    ) -> list[OnChainAuthorizationRecord]:
        stmt = (
            select(OnChainAuthorizationRecord)
            .options(selectinload(OnChainAuthorizationRecord.wallet_approval))
            .order_by(desc(OnChainAuthorizationRecord.submitted_at))
        )
        if wallet_account_id is not None:
            stmt = stmt.join(WalletApprovalState).where(
                WalletApprovalState.wallet_account_id == wallet_account_id
            )
        return list((await self.session.scalars(stmt)).all())

    async def add_drift_event(self, event: ComplianceDriftEvent) -> ComplianceDriftEvent:
        self.session.add(event)
        await self.session.flush()
        return event

    async def get_drift_event(self, event_id: uuid.UUID) -> ComplianceDriftEvent | None:
        stmt = (
            select(ComplianceDriftEvent)
            .options(selectinload(ComplianceDriftEvent.wallet_approval))
            .where(ComplianceDriftEvent.id == event_id)
        )
        return await self.session.scalar(stmt)

    async def list_drift_events(self, *, resolved: bool | None = None) -> list[ComplianceDriftEvent]:
        stmt = (
            select(ComplianceDriftEvent)
            .options(selectinload(ComplianceDriftEvent.wallet_approval))
            .order_by(desc(ComplianceDriftEvent.detected_at))
        )
        if resolved is False:
            stmt = stmt.where(ComplianceDriftEvent.resolved_at.is_(None))
        elif resolved is True:
            stmt = stmt.where(ComplianceDriftEvent.resolved_at.is_not(None))
        return list((await self.session.scalars(stmt)).all())
