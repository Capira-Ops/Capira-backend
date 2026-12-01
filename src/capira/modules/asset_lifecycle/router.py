"""FastAPI router for Module 1 — Asset Lifecycle & Minting Controller."""

import uuid

from fastapi import APIRouter, Depends, status

from capira.container import get_asset_lifecycle_service
from capira.modules.asset_lifecycle.schemas import (
    ApproveClawbackRequest,
    AssetConfigVersionResponse,
    AssetTransitionRequest,
    AuthorizationStateChangeResponse,
    CreateAssetRequest,
    CreateConfigVersionRequest,
    InitiateClawbackRequest,
    MintAssetRequest,
    RejectClawbackRequest,
    SupplyLedgerEntryResponse,
)
from capira.modules.asset_lifecycle.service import AssetLifecycleService

router = APIRouter(prefix="/v1/assets", tags=["Module 1: Asset Lifecycle & Minting"])


@router.get("", response_model=dict)
async def list_assets(
    service: AssetLifecycleService = Depends(get_asset_lifecycle_service),
):
    assets = await service.list_assets()
    return {"assets": [a.model_dump(mode="json") for a in assets]}


@router.post("", status_code=status.HTTP_201_CREATED, response_model=dict)
async def create_asset(
    body: CreateAssetRequest,
    service: AssetLifecycleService = Depends(get_asset_lifecycle_service),
):
    asset = await service.create_asset(body)
    return {"asset": asset.model_dump(mode="json")}


@router.get("/clawbacks", response_model=dict)
async def list_all_clawbacks(
    service: AssetLifecycleService = Depends(get_asset_lifecycle_service),
):
    events = await service.list_clawbacks()
    return {"clawback_events": [e.model_dump(mode="json") for e in events]}


@router.get("/{asset_id}", response_model=dict)
async def get_asset(
    asset_id: uuid.UUID,
    service: AssetLifecycleService = Depends(get_asset_lifecycle_service),
):
    asset = await service.get_asset(asset_id)
    return {"asset": asset.model_dump(mode="json")}


@router.post("/{asset_id}/config-versions", status_code=status.HTTP_201_CREATED, response_model=dict)
async def create_config_version(
    asset_id: uuid.UUID,
    body: CreateConfigVersionRequest,
    service: AssetLifecycleService = Depends(get_asset_lifecycle_service),
):
    cfg = await service.create_config_version(asset_id, body)
    return {"config_version": AssetConfigVersionResponse.model_validate(cfg).model_dump(mode="json")}


@router.post("/{asset_id}/activate", response_model=dict)
async def activate_asset(
    asset_id: uuid.UUID,
    body: AssetTransitionRequest | None = None,
    service: AssetLifecycleService = Depends(get_asset_lifecycle_service),
):
    asset = await service.activate_asset(asset_id, body)
    return {"asset": asset.model_dump(mode="json")}


@router.post("/{asset_id}/freeze", response_model=dict)
async def freeze_asset(
    asset_id: uuid.UUID,
    body: AssetTransitionRequest,
    service: AssetLifecycleService = Depends(get_asset_lifecycle_service),
):
    asset = await service.transition_asset_status(asset_id, "frozen", body)
    return {"asset": asset.model_dump(mode="json")}


@router.post("/{asset_id}/unfreeze", response_model=dict)
async def unfreeze_asset(
    asset_id: uuid.UUID,
    body: AssetTransitionRequest,
    service: AssetLifecycleService = Depends(get_asset_lifecycle_service),
):
    asset = await service.transition_asset_status(asset_id, "active", body)
    return {"asset": asset.model_dump(mode="json")}


@router.post("/{asset_id}/mature", response_model=dict)
async def mature_asset(
    asset_id: uuid.UUID,
    body: AssetTransitionRequest,
    service: AssetLifecycleService = Depends(get_asset_lifecycle_service),
):
    asset = await service.transition_asset_status(asset_id, "matured", body)
    return {"asset": asset.model_dump(mode="json")}


@router.get("/{asset_id}/state-changes", response_model=dict)
async def list_state_changes(
    asset_id: uuid.UUID,
    service: AssetLifecycleService = Depends(get_asset_lifecycle_service),
):
    changes = await service.list_state_changes(asset_id)
    return {
        "state_changes": [
            AuthorizationStateChangeResponse.model_validate(c).model_dump(mode="json")
            for c in changes
        ]
    }


@router.post("/{asset_id}/mint", status_code=status.HTTP_202_ACCEPTED, response_model=dict)
async def mint_asset(
    asset_id: uuid.UUID,
    body: MintAssetRequest,
    service: AssetLifecycleService = Depends(get_asset_lifecycle_service),
):
    entry = await service.mint_asset(asset_id, body)
    return {
        "supply_ledger_entry_id": str(entry.id),
        "status": "submitted" if entry.status == "pending" else entry.status,
        "stellar_tx_hash": entry.stellar_tx_hash,
    }


@router.get("/{asset_id}/mint/{entry_id}", response_model=dict)
async def get_mint_status(
    asset_id: uuid.UUID,
    entry_id: uuid.UUID,
    service: AssetLifecycleService = Depends(get_asset_lifecycle_service),
):
    entry = await service.get_mint_entry(asset_id, entry_id)
    return {
        "supply_ledger_entry_id": str(entry.id),
        "status": entry.status,
        "stellar_tx_hash": entry.stellar_tx_hash,
        "amount": str(entry.amount),
    }


@router.get("/{asset_id}/supply-ledger", response_model=dict)
async def list_supply_ledger(
    asset_id: uuid.UUID,
    service: AssetLifecycleService = Depends(get_asset_lifecycle_service),
):
    entries = await service.list_supply_entries(asset_id)
    return {
        "entries": [
            SupplyLedgerEntryResponse.model_validate(e).model_dump(mode="json") for e in entries
        ]
    }


@router.post("/{asset_id}/clawback", status_code=status.HTTP_201_CREATED, response_model=dict)
async def initiate_clawback(
    asset_id: uuid.UUID,
    body: InitiateClawbackRequest,
    service: AssetLifecycleService = Depends(get_asset_lifecycle_service),
):
    event = await service.initiate_clawback(asset_id, body)
    return {
        "clawback_event_id": str(event.id),
        "status": event.approval_status,
        "clawback_event": event.model_dump(mode="json"),
    }


@router.get("/{asset_id}/clawbacks", response_model=dict)
async def list_asset_clawbacks(
    asset_id: uuid.UUID,
    service: AssetLifecycleService = Depends(get_asset_lifecycle_service),
):
    events = await service.list_clawbacks(asset_id)
    return {"clawback_events": [e.model_dump(mode="json") for e in events]}


@router.post("/{asset_id}/clawback/{event_id}/approve", response_model=dict)
async def approve_clawback(
    asset_id: uuid.UUID,
    event_id: uuid.UUID,
    body: ApproveClawbackRequest,
    service: AssetLifecycleService = Depends(get_asset_lifecycle_service),
):
    event = await service.approve_clawback(asset_id, event_id, body)
    return {
        "clawback_event": event.model_dump(mode="json"),
        "approvals_received": event.approvals_received,
        "approvals_required": event.approvals_required,
    }


@router.post("/{asset_id}/clawback/{event_id}/reject", response_model=dict)
async def reject_clawback(
    asset_id: uuid.UUID,
    event_id: uuid.UUID,
    body: RejectClawbackRequest,
    service: AssetLifecycleService = Depends(get_asset_lifecycle_service),
):
    event = await service.reject_clawback(asset_id, event_id, body)
    return {"clawback_event": event.model_dump(mode="json")}
