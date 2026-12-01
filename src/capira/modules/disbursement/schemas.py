"""Pydantic schemas for Module 4 — Disbursement & Queueing Pipeline."""

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class CreateDisbursementRunRequest(BaseModel):
    distribution_calc_id: uuid.UUID
    base_fee_stroops: int = Field(default=100, ge=100)
    fee_bump_multiplier: Decimal = Field(default=Decimal("1.50"), ge=Decimal("1.00"))
    congestion_threshold_ms: int = Field(default=5000, ge=100)


class FeeStrategyConfigResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    disbursement_run_id: uuid.UUID
    base_fee_stroops: int
    fee_bump_multiplier: Decimal
    congestion_threshold_ms: int


class PaymentInstructionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    disbursement_run_id: uuid.UUID
    holder_account_id: str
    amount: Decimal
    idempotency_key: str
    status: str
    stellar_tx_hash: str | None
    retry_count: int
    last_error: str | None
    submitted_at: datetime | None
    confirmed_at: datetime | None
    created_at: datetime


class DeadLetterPaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    payment_instruction_id: uuid.UUID
    holder_account_id: str | None = None
    amount: Decimal | None = None
    failure_reason: str
    escalated_to_compliance: bool
    created_at: datetime


class DisbursementRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    distribution_calc_id: uuid.UUID
    corporate_action_id: uuid.UUID
    asset_id: uuid.UUID
    status: str
    total_instructions: int
    confirmed_count: int
    failed_count: int
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    fee_strategy: FeeStrategyConfigResponse | None = None
