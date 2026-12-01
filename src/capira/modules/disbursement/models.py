"""Module 4 SQLAlchemy models (schema: disbursement)."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from capira.database import GUID, Base, ExactNumeric
from capira.shared.ids import uuid7


class DisbursementRun(Base):
    __tablename__ = "disbursement_runs"
    __table_args__ = {"schema": "disbursement"}

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    distribution_calc_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, unique=True
    )  # idempotent on distribution_calc_id (cross-module ref to M3)
    corporate_action_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    asset_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    total_instructions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    confirmed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    fee_strategy: Mapped["FeeStrategyConfig | None"] = relationship(
        back_populates="disbursement_run", uselist=False
    )
    instructions: Mapped[list["PaymentInstruction"]] = relationship(
        back_populates="disbursement_run"
    )


class PaymentInstruction(Base):
    __tablename__ = "payment_instructions"
    __table_args__ = (
        Index("idx_payment_instructions_run", "disbursement_run_id", "status"),
        Index("idx_payment_instructions_retry", "status"),
        {"schema": "disbursement"},
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    disbursement_run_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("disbursement.disbursement_runs.id"), nullable=False
    )
    holder_account_id: Mapped[str] = mapped_column(String(56), nullable=False)
    amount: Mapped[Decimal] = mapped_column(ExactNumeric(38, 18), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued")
    stellar_tx_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    disbursement_run: Mapped[DisbursementRun] = relationship(back_populates="instructions")
    dead_letter: Mapped["DeadLetterPayment | None"] = relationship(
        back_populates="payment_instruction", uselist=False
    )


class FeeStrategyConfig(Base):
    __tablename__ = "fee_strategy_configs"
    __table_args__ = {"schema": "disbursement"}

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    disbursement_run_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("disbursement.disbursement_runs.id"), nullable=False, unique=True
    )
    base_fee_stroops: Mapped[int] = mapped_column(BigInteger, nullable=False, default=100)
    fee_bump_multiplier: Mapped[Decimal] = mapped_column(
        ExactNumeric(4, 2), nullable=False, default=Decimal("1.50")
    )
    congestion_threshold_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=5000)

    disbursement_run: Mapped[DisbursementRun] = relationship(back_populates="fee_strategy")


class DeadLetterPayment(Base):
    __tablename__ = "dead_letter_payments"
    __table_args__ = {"schema": "disbursement"}

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    payment_instruction_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("disbursement.payment_instructions.id"), nullable=False, unique=True
    )
    failure_reason: Mapped[str] = mapped_column(String(48), nullable=False)
    escalated_to_compliance: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    payment_instruction: Mapped[PaymentInstruction] = relationship(back_populates="dead_letter")
