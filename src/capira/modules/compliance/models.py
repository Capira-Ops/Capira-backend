"""Module 2 SQLAlchemy models (schema: compliance)."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from capira.database import GUID, Base
from capira.shared.ids import uuid7


class ComplianceProvider(Base):
    __tablename__ = "compliance_providers"
    __table_args__ = {"schema": "compliance"}

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    provider_name: Mapped[str] = mapped_column(String(64), nullable=False)
    adapter_type: Mapped[str] = mapped_column(String(32), nullable=False)
    api_base_url: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class WalletApprovalState(Base):
    __tablename__ = "wallet_approval_states"
    __table_args__ = (
        UniqueConstraint("wallet_account_id", "asset_id", name="uq_wallet_asset_approval"),
        Index("idx_wallet_approval_asset", "asset_id", "status"),
        {"schema": "compliance"},
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    wallet_account_id: Mapped[str] = mapped_column(String(56), nullable=False)
    asset_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)  # cross-module ref to M1
    provider_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("compliance.compliance_providers.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    provider_reference_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    restriction_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    jurisdiction: Mapped[str] = mapped_column(String(8), nullable=False, default="US")
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    provider: Mapped[ComplianceProvider] = relationship()
    auth_records: Mapped[list["OnChainAuthorizationRecord"]] = relationship(
        back_populates="wallet_approval"
    )


class OnChainAuthorizationRecord(Base):
    __tablename__ = "on_chain_authorization_records"
    __table_args__ = {"schema": "compliance"}

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    wallet_approval_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("compliance.wallet_approval_states.id"), nullable=False
    )
    stellar_tx_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    operation_type: Mapped[str] = mapped_column(String(20), nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    wallet_approval: Mapped[WalletApprovalState] = relationship(back_populates="auth_records")


class ComplianceDriftEvent(Base):
    __tablename__ = "compliance_drift_events"
    __table_args__ = (
        Index("idx_drift_unresolved", "resolved_at"),
        {"schema": "compliance"},
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    wallet_approval_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("compliance.wallet_approval_states.id"), nullable=False
    )
    off_chain_status: Mapped[str] = mapped_column(String(24), nullable=False)
    on_chain_status: Mapped[str] = mapped_column(String(24), nullable=False)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution: Mapped[str | None] = mapped_column(String(32), nullable=True)

    wallet_approval: Mapped[WalletApprovalState] = relationship()
