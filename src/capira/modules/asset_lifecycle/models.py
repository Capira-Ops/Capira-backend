"""Module 1 SQLAlchemy models (schema: asset_lifecycle)."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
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


class TokenizedAsset(Base):
    __tablename__ = "tokenized_assets"
    __table_args__ = (
        CheckConstraint(
            "CAST(current_supply AS NUMERIC) <= CAST(supply_cap AS NUMERIC)",
            name="supply_within_cap",
        ),
        CheckConstraint("CAST(supply_cap AS NUMERIC) > 0", name="positive_supply_cap"),
        {"schema": "asset_lifecycle"},
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    asset_code: Mapped[str] = mapped_column(String(12), nullable=False, unique=True)
    issuer_account_id: Mapped[str] = mapped_column(String(56), nullable=False)
    instrument_type: Mapped[str] = mapped_column(String(32), nullable=False)
    supply_cap: Mapped[Decimal] = mapped_column(ExactNumeric(38, 18), nullable=False)
    current_supply: Mapped[Decimal] = mapped_column(
        ExactNumeric(38, 18), nullable=False, default=Decimal("0")
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    config_versions: Mapped[list["AssetConfigVersion"]] = relationship(
        back_populates="asset", order_by="desc(AssetConfigVersion.version_number)"
    )


class AssetConfigVersion(Base):
    __tablename__ = "asset_config_versions"
    __table_args__ = (
        UniqueConstraint("asset_id", "version_number", name="uq_asset_config_version"),
        Index("idx_asset_config_versions_asset", "asset_id", "version_number"),
        {"schema": "asset_lifecycle"},
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    asset_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("asset_lifecycle.tokenized_assets.id"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    auth_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    auth_revocable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    clawback_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    effective_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    approved_by: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    asset: Mapped[TokenizedAsset] = relationship(back_populates="config_versions")


class AuthorizationStateChange(Base):
    __tablename__ = "authorization_state_changes"
    __table_args__ = (
        Index("idx_auth_changes_asset", "asset_id", "created_at"),
        {"schema": "asset_lifecycle"},
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    asset_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("asset_lifecycle.tokenized_assets.id"), nullable=False
    )
    from_state: Mapped[str] = mapped_column(String(20), nullable=False)
    to_state: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    requested_by: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    stellar_tx_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class ClawbackEvent(Base):
    __tablename__ = "clawback_events"
    __table_args__ = (
        Index("idx_clawback_asset", "asset_id", "approval_status"),
        {"schema": "asset_lifecycle"},
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    asset_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("asset_lifecycle.tokenized_assets.id"), nullable=False
    )
    target_account_id: Mapped[str] = mapped_column(String(56), nullable=False)
    amount: Mapped[Decimal] = mapped_column(ExactNumeric(38, 18), nullable=False)
    justification: Mapped[str] = mapped_column(Text, nullable=False)
    approval_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending_approval"
    )
    approvals_required: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    approvals_received: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stellar_tx_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    approvals: Mapped[list["ClawbackApproval"]] = relationship(back_populates="clawback_event")


class ClawbackApproval(Base):
    """Junction table providing auditable per-approver attestation records (Tech PRD Section 11)."""

    __tablename__ = "clawback_approvals"
    __table_args__ = (
        UniqueConstraint("clawback_event_id", "approver_id", name="uq_clawback_approver"),
        {"schema": "asset_lifecycle"},
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    clawback_event_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("asset_lifecycle.clawback_events.id"), nullable=False
    )
    approver_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False, default="approve")
    attestation_method: Mapped[str] = mapped_column(
        String(32), nullable=False, default="hsm_signature"
    )
    signature: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    clawback_event: Mapped[ClawbackEvent] = relationship(back_populates="approvals")


class SupplyLedgerEntry(Base):
    __tablename__ = "supply_ledger_entries"
    __table_args__ = (
        Index("idx_supply_ledger_asset", "asset_id", "created_at"),
        {"schema": "asset_lifecycle"},
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid7)
    asset_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("asset_lifecycle.tokenized_assets.id"), nullable=False
    )
    entry_type: Mapped[str] = mapped_column(String(20), nullable=False)
    amount: Mapped[Decimal] = mapped_column(ExactNumeric(38, 18), nullable=False)
    destination_account_id: Mapped[str | None] = mapped_column(String(56), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="confirmed")
    stellar_tx_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
