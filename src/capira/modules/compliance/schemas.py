"""Pydantic schemas for Module 2 — Compliance & Ledger Guard."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CreateComplianceProviderRequest(BaseModel):
    provider_name: str = Field(..., min_length=2, max_length=64)
    adapter_type: Literal["mock_kyc", "sumsub", "chainalysis"]
    api_base_url: str = Field(..., min_length=5)


class ComplianceProviderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    provider_name: str
    adapter_type: str
    api_base_url: str
    is_active: bool
    created_at: datetime


class VerifyWalletRequest(BaseModel):
    asset_id: uuid.UUID
    provider_id: uuid.UUID
    jurisdiction: str = Field(default="US", min_length=2, max_length=8)
    auto_authorize_on_chain: bool = True


class RestrictWalletRequest(BaseModel):
    asset_id: uuid.UUID
    reason: str = Field(..., min_length=3)
    severity: Literal["low", "medium", "high", "critical"] = "medium"


class ResolveDriftRequest(BaseModel):
    resolution: Literal["reconciled_on_chain", "reconciled_off_chain", "manual_override"]


class OnChainAuthorizationRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    wallet_approval_id: uuid.UUID
    stellar_tx_hash: str
    operation_type: str
    submitted_at: datetime
    confirmed_at: datetime | None


class WalletApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    wallet_account_id: str
    asset_id: uuid.UUID
    provider_id: uuid.UUID
    status: str
    provider_reference_id: str | None
    restriction_reason: str | None
    jurisdiction: str
    last_verified_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ComplianceDriftEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    wallet_approval_id: uuid.UUID
    wallet_account_id: str | None = None
    asset_id: uuid.UUID | None = None
    off_chain_status: str
    on_chain_status: str
    detected_at: datetime
    resolved_at: datetime | None
    resolution: str | None
