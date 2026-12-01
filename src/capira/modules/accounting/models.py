"""Module 5 SQLAlchemy models (schema: accounting)."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from capira.database import GUID, Base, ExactNumeric
from capira.shared.ids import uuid7


class JournalEntry(Base):
    __tablename__ = "journal_entries"
    __table_args__ = (
        CheckConstraint("CAST(amount AS NUMERIC) > 0", name="nonzero_amount"),
        Index("idx_journal_source", "source_module", "source_reference_id"),
        {"schema": "accounting"},
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    entry_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_reference_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    source_module: Mapped[str] = mapped_column(String(32), nullable=False)
    debit_account: Mapped[str] = mapped_column(String(128), nullable=False)
    credit_account: Mapped[str] = mapped_column(String(128), nullable=False)
    amount: Mapped[Decimal] = mapped_column(ExactNumeric(38, 18), nullable=False)
    currency: Mapped[str] = mapped_column(String(4), nullable=False, default="USD")
    posted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class TaxWithholdingRecord(Base):
    __tablename__ = "tax_withholding_records"
    __table_args__ = (
        Index("idx_tax_withholding_payment", "payment_instruction_id"),
        {"schema": "accounting"},
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    payment_instruction_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    jurisdiction: Mapped[str] = mapped_column(String(8), nullable=False)
    withholding_rate: Mapped[Decimal] = mapped_column(ExactNumeric(5, 4), nullable=False)
    gross_amount: Mapped[Decimal] = mapped_column(ExactNumeric(38, 18), nullable=False)
    withheld_amount: Mapped[Decimal] = mapped_column(ExactNumeric(38, 18), nullable=False)
    net_amount: Mapped[Decimal] = mapped_column(ExactNumeric(38, 18), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class ReconciliationReport(Base):
    __tablename__ = "reconciliation_reports"
    __table_args__ = (
        Index("idx_reconciliation_action", "corporate_action_id"),
        {"schema": "accounting"},
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    corporate_action_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    distribution_total: Mapped[Decimal] = mapped_column(ExactNumeric(38, 18), nullable=False)
    disbursement_total: Mapped[Decimal] = mapped_column(ExactNumeric(38, 18), nullable=False)
    journal_total: Mapped[Decimal] = mapped_column(ExactNumeric(38, 18), nullable=False)
    is_reconciled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    discrepancy_amount: Mapped[Decimal] = mapped_column(
        ExactNumeric(38, 18), nullable=False, default=Decimal("0")
    )
    soroban_commitment_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class PerformanceReportSnapshot(Base):
    __tablename__ = "performance_report_snapshots"
    __table_args__ = (
        Index("idx_performance_asset", "asset_id", "generated_at"),
        {"schema": "accounting"},
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    asset_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    asset_code: Mapped[str] = mapped_column(String(12), nullable=False)
    outstanding_supply: Mapped[Decimal] = mapped_column(ExactNumeric(38, 18), nullable=False)
    cumulative_yield_distributed: Mapped[Decimal] = mapped_column(
        ExactNumeric(38, 18), nullable=False
    )
    total_distributions_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
