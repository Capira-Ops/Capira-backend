"""FastAPI router for Module 3 — Corporate Actions & Dividend Snapshot Service."""

import uuid

from fastapi import APIRouter, Depends, Query, status

from capira.container import get_corporate_actions_service
from capira.modules.corporate_actions.schemas import (
    CalculateDistributionRequest,
    CreateCorporateActionRequest,
    TriggerSnapshotRequest,
)
from capira.modules.corporate_actions.service import CorporateActionsService

router = APIRouter(
    prefix="/v1/corporate-actions",
    tags=["Module 3: Corporate Actions & Dividend Snapshot"],
)


@router.get("", response_model=dict)
async def list_corporate_actions(
    asset_id: uuid.UUID | None = Query(default=None),
    service: CorporateActionsService = Depends(get_corporate_actions_service),
):
    actions = await service.list_corporate_actions(asset_id=asset_id)
    return {"corporate_actions": [a.model_dump(mode="json") for a in actions]}


@router.post("", status_code=status.HTTP_201_CREATED, response_model=dict)
async def create_corporate_action(
    body: CreateCorporateActionRequest,
    service: CorporateActionsService = Depends(get_corporate_actions_service),
):
    action = await service.create_corporate_action(body)
    return {"corporate_action_event": action.model_dump(mode="json")}


@router.get("/{action_id}", response_model=dict)
async def get_corporate_action(
    action_id: uuid.UUID,
    service: CorporateActionsService = Depends(get_corporate_actions_service),
):
    action = await service.get_corporate_action(action_id)
    return {"corporate_action_event": action.model_dump(mode="json")}


@router.post("/{action_id}/snapshot", status_code=status.HTTP_202_ACCEPTED, response_model=dict)
async def take_snapshot(
    action_id: uuid.UUID,
    body: TriggerSnapshotRequest | None = None,
    service: CorporateActionsService = Depends(get_corporate_actions_service),
):
    snapshot = await service.take_snapshot(action_id, body)
    return {
        "snapshot_id": str(snapshot.id),
        "status": "snapshot_complete",
        "snapshot": snapshot.model_dump(mode="json"),
    }


@router.get("/{action_id}/snapshot", response_model=dict)
async def get_snapshot(
    action_id: uuid.UUID,
    service: CorporateActionsService = Depends(get_corporate_actions_service),
):
    snapshot = await service.get_snapshot(action_id)
    return {
        "snapshot": snapshot.model_dump(mode="json"),
        "holder_count": snapshot.total_holder_count,
        "total_supply_at_snapshot": str(snapshot.total_supply_at_snapshot),
    }


@router.post("/{action_id}/calculate", response_model=dict)
async def calculate_distribution(
    action_id: uuid.UUID,
    body: CalculateDistributionRequest | None = None,
    service: CorporateActionsService = Depends(get_corporate_actions_service),
):
    calc, batches = await service.calculate(action_id, body)
    return {
        "distribution_calculation_id": str(calc.id),
        "total_distributed": str(calc.total_distributed),
        "rounding_remainder": str(calc.rounding_remainder),
        "calculation": calc.model_dump(mode="json"),
        "payment_batches": [b.model_dump(mode="json") for b in batches],
    }


@router.post("/{action_id}/revert-calculation", response_model=dict)
async def revert_calculation(
    action_id: uuid.UUID,
    service: CorporateActionsService = Depends(get_corporate_actions_service),
):
    action = await service.revert_calculation(action_id)
    return {"corporate_action_event": action.model_dump(mode="json")}


@router.post("/{action_id}/finalize", status_code=status.HTTP_202_ACCEPTED, response_model=dict)
async def finalize_corporate_action(
    action_id: uuid.UUID,
    service: CorporateActionsService = Depends(get_corporate_actions_service),
):
    return await service.finalize(action_id)


@router.get("/{action_id}/commitment", response_model=dict)
async def verify_commitment(
    action_id: uuid.UUID,
    service: CorporateActionsService = Depends(get_corporate_actions_service),
):
    return await service.get_commitment_verification(action_id)
