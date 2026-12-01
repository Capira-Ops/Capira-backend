"""Module 3 SQLAlchemy models (schema: corporate_actions)."""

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
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from capira.database import GUID, Base, ExactNumeric
from capira.shared.ids import uuid7


class CorporateActionEvent(Base):
    __tablename__ = "corporate_action_events"
    __table_args__ = {"schema": "corporate_actions"}

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    asset_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)  # cross-module ref to M1
    action_type: Mapped[str] = mapped_column(String(24), nullable=False)
    declared_amount: Mapped[Decimal] = mapped_column(ExactNumeric(38, 18), nullable=False)
    declared_currency: Mapped[str] = mapped_column(String(4), nullable=False, default="USD")
    payout_currency: Mapped[str] = mapped_column(String(4), nullable=False, default="USD")
    scheduled_snapshot_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="scheduled")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class LedgerSnapshot(Base):
    __tablename__ = "ledger_snapshots"
    __table_args__ = (
        Index("idx_snapshots_action", "corporate_action_id"),
        {"schema": "corporate_actions"},
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    corporate_action_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("corporate_actions.corporate_action_events.id"), nullable=False
    )
    stellar_ledger_sequence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    rpc_node_source: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_taken_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    total_holder_count: Mapped[int] = mapped_column(Integer, nullable=False)
    total_supply_at_snapshot: Mapped[Decimal] = mapped_column(
        ExactNumeric(38, 18), nullable=False
    )

    holder_balances: Mapped[list["HolderBalanceRecord"]] = relationship(
        back_populates="snapshot", order_by="HolderBalanceRecord.holder_account_id"
    )


class HolderBalanceRecord(Base):
    __tablename__ = "holder_balance_records"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "holder_account_id", name="uq_snapshot_holder"),
        Index("idx_holder_balances_snapshot", "snapshot_id"),
        {"schema": "corporate_actions"},
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("corporate_actions.ledger_snapshots.id"), nullable=False
    )
    holder_account_id: Mapped[str] = mapped_column(String(56), nullable=False)
    balance: Mapped[Decimal] = mapped_column(ExactNumeric(38, 18), nullable=False)

    snapshot: Mapped[LedgerSnapshot] = relationship(back_populates="holder_balances")


class DistributionCalculation(Base):
    __tablename__ = "distribution_calculations"
    __table_args__ = {"schema": "corporate_actions"}

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    corporate_action_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("corporate_actions.corporate_action_events.id"), nullable=False
    )
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("corporate_actions.ledger_snapshots.id"), nullable=False
    )
    rounding_policy: Mapped[str] = mapped_column(
        String(24), nullable=False, default="remainder_to_issuer"
    )
    fx_rate_used: Mapped[Decimal | None] = mapped_column(ExactNumeric(20, 10), nullable=True)
    fx_rate_source: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_distributed: Mapped[Decimal] = mapped_column(ExactNumeric(38, 18), nullable=False)
    rounding_remainder: Mapped[Decimal] = mapped_column(
        ExactNumeric(38, 18), nullable=False, default=Decimal("0")
    )
    commitment_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    soroban_tx_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class PaymentArrayBatch(Base):
    __tablename__ = "payment_array_batches"
    __table_args__ = (
        Index("idx_payment_batches_calc", "distribution_calc_id", "handed_off_to_disbursement"),
        {"schema": "corporate_actions"},
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    distribution_calc_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("corporate_actions.distribution_calculations.id"), nullable=False
    )
    holder_account_id: Mapped[str] = mapped_column(String(56), nullable=False)
    holder_balance: Mapped[Decimal] = mapped_column(ExactNumeric(38, 18), nullable=False)
    pro_rata_amount: Mapped[Decimal] = mapped_column(ExactNumeric(38, 18), nullable=False)
    handed_off_to_disbursement: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
