"""Pydantic schemas for Module 5 — Financial Accounting & Reporting Core."""

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class ReconcileRequest(BaseModel):
    corporate_action_id: uuid.UUID


class JournalEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entry_type: str
    source_reference_id: uuid.UUID
    source_module: str
    debit_account: str
    credit_account: str
    amount: Decimal
    currency: str
    posted_at: datetime


class TaxWithholdingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    payment_instruction_id: uuid.UUID
    jurisdiction: str
    withholding_rate: Decimal
    gross_amount: Decimal
    withheld_amount: Decimal
    net_amount: Decimal
    created_at: datetime


class ReconciliationReportResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    corporate_action_id: uuid.UUID
    distribution_total: Decimal
    disbursement_total: Decimal
    journal_total: Decimal
    is_reconciled: bool
    discrepancy_amount: Decimal
    soroban_commitment_verified: bool
    generated_at: datetime


class PerformanceReportResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    asset_id: uuid.UUID
    asset_code: str
    outstanding_supply: Decimal
    cumulative_yield_distributed: Decimal
    total_distributions_count: int
    generated_at: datetime
