"""Pydantic schemas for Module 3 — Corporate Actions & Dividend Snapshot Service."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CreateCorporateActionRequest(BaseModel):
    asset_id: uuid.UUID
    action_type: Literal["dividend", "coupon", "redemption"]
    declared_amount: Decimal = Field(..., gt=Decimal("0"))
    declared_currency: str = Field(default="USD", min_length=3, max_length=4)
    payout_currency: str = Field(default="USD", min_length=3, max_length=4)
    scheduled_snapshot_at: datetime

    @field_validator("declared_amount", mode="before")
    @classmethod
    def reject_float(cls, v):
        if isinstance(v, float):
            raise ValueError("declared_amount must not be a float")
        return v


class TriggerSnapshotRequest(BaseModel):
    target_ledger_sequence: int | None = Field(default=None, gt=0)
    rpc_node_source: str | None = None


class CalculateDistributionRequest(BaseModel):
    rounding_policy: Literal["remainder_to_issuer"] = "remainder_to_issuer"
    override_fx_rate: Decimal | None = Field(default=None, gt=Decimal("0"))

    @field_validator("override_fx_rate", mode="before")
    @classmethod
    def reject_float(cls, v):
        if isinstance(v, float):
            raise ValueError("override_fx_rate must not be a float")
        return v


class HolderBalanceRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    holder_account_id: str
    balance: Decimal


class LedgerSnapshotResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    corporate_action_id: uuid.UUID
    stellar_ledger_sequence: int
    rpc_node_source: str
    snapshot_taken_at: datetime
    total_holder_count: int
    total_supply_at_snapshot: Decimal
    holder_balances: list[HolderBalanceRecordResponse] = []


class DistributionCalculationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    corporate_action_id: uuid.UUID
    snapshot_id: uuid.UUID
    rounding_policy: str
    fx_rate_used: Decimal | None
    fx_rate_source: str | None
    total_distributed: Decimal
    rounding_remainder: Decimal
    commitment_hash: str | None
    soroban_tx_hash: str | None
    computed_at: datetime


class PaymentArrayBatchResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    distribution_calc_id: uuid.UUID
    holder_account_id: str
    holder_balance: Decimal
    pro_rata_amount: Decimal
    handed_off_to_disbursement: bool
    created_at: datetime


class CorporateActionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    asset_id: uuid.UUID
    action_type: str
    declared_amount: Decimal
    declared_currency: str
    payout_currency: str
    scheduled_snapshot_at: datetime
    status: str
    created_at: datetime
    latest_snapshot: LedgerSnapshotResponse | None = None
    latest_calculation: DistributionCalculationResponse | None = None
