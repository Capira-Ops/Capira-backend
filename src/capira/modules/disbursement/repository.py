"""Repository layer for Module 4 — Disbursement & Queueing Pipeline."""

import uuid
from decimal import Decimal

from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from capira.modules.disbursement.models import (
    DeadLetterPayment,
    DisbursementRun,
    FeeStrategyConfig,
    PaymentInstruction,
)


class DisbursementRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_run(self, run_id: uuid.UUID) -> DisbursementRun | None:
        stmt = (
            select(DisbursementRun)
            .options(selectinload(DisbursementRun.fee_strategy))
            .where(DisbursementRun.id == run_id)
        )
        return await self.session.scalar(stmt)

    async def get_run_by_calc_id(self, distribution_calc_id: uuid.UUID) -> DisbursementRun | None:
        stmt = (
            select(DisbursementRun)
            .options(selectinload(DisbursementRun.fee_strategy))
            .where(DisbursementRun.distribution_calc_id == distribution_calc_id)
        )
        return await self.session.scalar(stmt)

    async def list_runs(self) -> list[DisbursementRun]:
        stmt = (
            select(DisbursementRun)
            .options(selectinload(DisbursementRun.fee_strategy))
            .order_by(desc(DisbursementRun.created_at))
        )
        return list((await self.session.scalars(stmt)).all())

    async def add_run(self, run: DisbursementRun) -> DisbursementRun:
        self.session.add(run)
        await self.session.flush()
        return run

    async def add_fee_strategy(self, cfg: FeeStrategyConfig) -> FeeStrategyConfig:
        self.session.add(cfg)
        await self.session.flush()
        return cfg

    async def add_instruction(self, inst: PaymentInstruction) -> PaymentInstruction:
        self.session.add(inst)
        await self.session.flush()
        return inst

    async def get_instruction_by_idempotency_key(
        self, idempotency_key: str
    ) -> PaymentInstruction | None:
        return await self.session.scalar(
            select(PaymentInstruction).where(
                PaymentInstruction.idempotency_key == idempotency_key
            )
        )

    async def list_instructions(
        self, run_id: uuid.UUID, *, status: str | None = None
    ) -> list[PaymentInstruction]:
        stmt = (
            select(PaymentInstruction)
            .where(PaymentInstruction.disbursement_run_id == run_id)
            .order_by(PaymentInstruction.holder_account_id)
        )
        if status is not None:
            stmt = stmt.where(PaymentInstruction.status == status)
        return list((await self.session.scalars(stmt)).all())

    async def list_actionable_instructions(self, run_id: uuid.UUID) -> list[PaymentInstruction]:
        stmt = (
            select(PaymentInstruction)
            .where(
                PaymentInstruction.disbursement_run_id == run_id,
                PaymentInstruction.status.in_(["queued", "retry_scheduled"]),
            )
            .order_by(PaymentInstruction.holder_account_id)
        )
        return list((await self.session.scalars(stmt)).all())

    async def atomic_claim_instruction(self, instruction_id: uuid.UUID) -> bool:
        """Atomically claims a queued/retry_scheduled instruction to prevent duplicate submission."""
        stmt = (
            update(PaymentInstruction)
            .where(
                PaymentInstruction.id == instruction_id,
                PaymentInstruction.status.in_(["queued", "retry_scheduled"]),
            )
            .values(status="submitted")
        )
        result = await self.session.execute(stmt)
        await self.session.flush()
        return (result.rowcount or 0) == 1

    async def add_dead_letter(self, dlp: DeadLetterPayment) -> DeadLetterPayment:
        self.session.add(dlp)
        await self.session.flush()
        return dlp

    async def get_dead_letter_by_instruction(
        self, instruction_id: uuid.UUID
    ) -> DeadLetterPayment | None:
        return await self.session.scalar(
            select(DeadLetterPayment).where(
                DeadLetterPayment.payment_instruction_id == instruction_id
            )
        )

    async def list_dead_letters(self, run_id: uuid.UUID) -> list[DeadLetterPayment]:
        stmt = (
            select(DeadLetterPayment)
            .join(PaymentInstruction)
            .options(selectinload(DeadLetterPayment.payment_instruction))
            .where(PaymentInstruction.disbursement_run_id == run_id)
            .order_by(desc(DeadLetterPayment.created_at))
        )
        return list((await self.session.scalars(stmt)).all())

    async def sum_confirmed_for_action(self, corporate_action_id: uuid.UUID) -> Decimal:
        stmt = (
            select(PaymentInstruction.amount)
            .join(DisbursementRun)
            .where(
                DisbursementRun.corporate_action_id == corporate_action_id,
                PaymentInstruction.status == "confirmed",
            )
        )
        amounts = (await self.session.scalars(stmt)).all()
        return sum(amounts, Decimal("0"))
