"""Pydantic schemas for Module 1 — Asset Lifecycle & Minting Controller."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

InstrumentType = Literal["corporate_note", "commercial_paper", "bond"]
AssetStatus = Literal["draft", "active", "frozen", "matured"]
ClawbackStatus = Literal["pending_approval", "approved", "rejected", "executed", "expired"]


class CreateAssetRequest(BaseModel):
    asset_code: str = Field(..., min_length=1, max_length=12, pattern=r"^[A-Z0-9]+$")
    instrument_type: InstrumentType
    supply_cap: Decimal = Field(..., gt=Decimal("0"))
    issuer_account_id: str | None = Field(default=None, min_length=10, max_length=56)
    auth_required: bool = True
    auth_revocable: bool = True
    clawback_enabled: bool = False
    approved_by: uuid.UUID | None = None

    @field_validator("supply_cap", mode="before")
    @classmethod
    def reject_float(cls, v):
        if isinstance(v, float):
            raise ValueError("supply_cap must be a string or integer, never a float")
        return v


class CreateConfigVersionRequest(BaseModel):
    auth_required: bool = True
    auth_revocable: bool = True
    clawback_enabled: bool = False
    approved_by: uuid.UUID


class AssetTransitionRequest(BaseModel):
    reason: str = Field(..., min_length=3)
    requested_by: uuid.UUID | None = None
    approved_by: uuid.UUID | None = None


class MintAssetRequest(BaseModel):
    amount: Decimal = Field(..., gt=Decimal("0"))
    destination_account_id: str = Field(..., min_length=10, max_length=56)

    @field_validator("amount", mode="before")
    @classmethod
    def reject_float(cls, v):
        if isinstance(v, float):
            raise ValueError("amount must be a string or integer, never a float")
        return v


class InitiateClawbackRequest(BaseModel):
    target_account_id: str = Field(..., min_length=10, max_length=56)
    amount: Decimal = Field(..., gt=Decimal("0"))
    justification: str = Field(..., min_length=5)
    approvals_required: int = Field(default=2, ge=1, le=10)

    @field_validator("amount", mode="before")
    @classmethod
    def reject_float(cls, v):
        if isinstance(v, float):
            raise ValueError("amount must be a string or integer, never a float")
        return v


class ApproveClawbackRequest(BaseModel):
    approver_id: uuid.UUID
    attestation_method: Literal["hardware_key", "mfa_session", "hsm_signature"] = "hsm_signature"
    signature: str | None = None


class RejectClawbackRequest(BaseModel):
    approver_id: uuid.UUID
    reason: str = Field(default="Rejected by compliance/governance approver", min_length=3)


class AssetConfigVersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    asset_id: uuid.UUID
    version_number: int
    auth_required: bool
    auth_revocable: bool
    clawback_enabled: bool
    effective_from: datetime
    approved_by: uuid.UUID
    created_at: datetime


class AuthorizationStateChangeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    asset_id: uuid.UUID
    from_state: str
    to_state: str
    reason: str
    requested_by: uuid.UUID
    approved_by: uuid.UUID | None
    stellar_tx_hash: str | None
    created_at: datetime


class TokenizedAssetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    asset_code: str
    issuer_account_id: str
    instrument_type: str
    supply_cap: Decimal
    current_supply: Decimal
    status: str
    created_at: datetime
    updated_at: datetime
    latest_config: AssetConfigVersionResponse | None = None


class SupplyLedgerEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    asset_id: uuid.UUID
    entry_type: str
    amount: Decimal
    destination_account_id: str | None
    status: str
    stellar_tx_hash: str
    created_at: datetime


class ClawbackApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    clawback_event_id: uuid.UUID
    approver_id: uuid.UUID
    decision: str
    attestation_method: str
    approved_at: datetime


class ClawbackEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    asset_id: uuid.UUID
    target_account_id: str
    amount: Decimal
    justification: str
    approval_status: str
    approvals_required: int
    approvals_received: int
    stellar_tx_hash: str | None
    expires_at: datetime
    created_at: datetime
    executed_at: datetime | None
    approvals: list[ClawbackApprovalResponse] = []
