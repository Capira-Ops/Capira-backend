"""Repository layer for Module 3 — Corporate Actions & Dividend Snapshot Service."""

import uuid

from sqlalchemy import delete, desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from capira.modules.corporate_actions.models import (
    CorporateActionEvent,
    DistributionCalculation,
    HolderBalanceRecord,
    LedgerSnapshot,
    PaymentArrayBatch,
)


class CorporateActionsRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add_action(self, action: CorporateActionEvent) -> CorporateActionEvent:
        self.session.add(action)
        await self.session.flush()
        return action

    async def get_action(self, action_id: uuid.UUID) -> CorporateActionEvent | None:
        return await self.session.scalar(
            select(CorporateActionEvent).where(CorporateActionEvent.id == action_id)
        )

    async def list_actions(self, *, asset_id: uuid.UUID | None = None) -> list[CorporateActionEvent]:
        stmt = select(CorporateActionEvent).order_by(desc(CorporateActionEvent.created_at))
        if asset_id is not None:
            stmt = stmt.where(CorporateActionEvent.asset_id == asset_id)
        return list((await self.session.scalars(stmt)).all())

    async def add_snapshot(self, snapshot: LedgerSnapshot) -> LedgerSnapshot:
        self.session.add(snapshot)
        await self.session.flush()
        return snapshot

    async def get_latest_snapshot(self, corporate_action_id: uuid.UUID) -> LedgerSnapshot | None:
        stmt = (
            select(LedgerSnapshot)
            .options(selectinload(LedgerSnapshot.holder_balances))
            .where(LedgerSnapshot.corporate_action_id == corporate_action_id)
            .order_by(desc(LedgerSnapshot.snapshot_taken_at))
            .limit(1)
        )
        return await self.session.scalar(stmt)

    async def add_holder_balance(self, record: HolderBalanceRecord) -> HolderBalanceRecord:
        self.session.add(record)
        await self.session.flush()
        return record

    async def add_calculation(self, calc: DistributionCalculation) -> DistributionCalculation:
        self.session.add(calc)
        await self.session.flush()
        return calc

    async def get_calculation_by_id(self, calc_id: uuid.UUID) -> DistributionCalculation | None:
        return await self.session.scalar(
            select(DistributionCalculation).where(DistributionCalculation.id == calc_id)
        )

    async def get_latest_calculation(
        self, corporate_action_id: uuid.UUID
    ) -> DistributionCalculation | None:
        stmt = (
            select(DistributionCalculation)
            .where(DistributionCalculation.corporate_action_id == corporate_action_id)
            .order_by(desc(DistributionCalculation.computed_at))
            .limit(1)
        )
        return await self.session.scalar(stmt)

    async def clear_payment_batches(self, calc_id: uuid.UUID) -> None:
        await self.session.execute(
            delete(PaymentArrayBatch).where(PaymentArrayBatch.distribution_calc_id == calc_id)
        )

    async def add_payment_batch(self, batch: PaymentArrayBatch) -> PaymentArrayBatch:
        self.session.add(batch)
        await self.session.flush()
        return batch

    async def list_payment_batches(self, calc_id: uuid.UUID) -> list[PaymentArrayBatch]:
        stmt = (
            select(PaymentArrayBatch)
            .where(PaymentArrayBatch.distribution_calc_id == calc_id)
            .order_by(PaymentArrayBatch.holder_account_id)
        )
        return list((await self.session.scalars(stmt)).all())
