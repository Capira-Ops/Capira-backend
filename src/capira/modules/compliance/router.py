"""FastAPI router for Module 2 — Compliance & Ledger Guard."""

import uuid

from fastapi import APIRouter, Depends, Query, status

from capira.container import get_compliance_service
from capira.modules.compliance.schemas import (
    CreateComplianceProviderRequest,
    ResolveDriftRequest,
    RestrictWalletRequest,
    VerifyWalletRequest,
)
from capira.modules.compliance.service import ComplianceService

router = APIRouter(prefix="/v1/compliance", tags=["Module 2: Compliance & Ledger Guard"])


@router.get("/providers", response_model=dict)
async def list_providers(service: ComplianceService = Depends(get_compliance_service)):
    providers = await service.list_providers()
    return {"providers": [p.model_dump(mode="json") for p in providers]}


@router.post("/providers", status_code=status.HTTP_201_CREATED, response_model=dict)
async def create_provider(
    body: CreateComplianceProviderRequest,
    service: ComplianceService = Depends(get_compliance_service),
):
    provider = await service.create_provider(body)
    return {"provider": provider.model_dump(mode="json")}


@router.get("/wallets", response_model=dict)
async def list_wallets(
    asset_id: uuid.UUID | None = Query(default=None),
    wallet_status: str | None = Query(default=None, alias="status"),
    service: ComplianceService = Depends(get_compliance_service),
):
    wallets = await service.list_wallets(asset_id=asset_id, status=wallet_status)
    return {"wallets": [w.model_dump(mode="json") for w in wallets]}


@router.get("/authorizations", response_model=dict)
async def list_authorizations(
    wallet_account_id: str | None = Query(default=None),
    service: ComplianceService = Depends(get_compliance_service),
):
    records = await service.list_authorization_records(wallet_account_id=wallet_account_id)
    return {"authorization_records": records}


@router.post(
    "/wallets/{wallet_account_id}/verify",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=dict,
)
async def verify_wallet(
    wallet_account_id: str,
    body: VerifyWalletRequest,
    service: ComplianceService = Depends(get_compliance_service),
):
    approval = await service.verify_wallet(wallet_account_id, body)
    return {
        "wallet_approval_id": str(approval.id),
        "status": approval.status,
        "wallet_approval": approval.model_dump(mode="json"),
    }


@router.post("/wallets/{wallet_account_id}/authorize", response_model=dict)
async def confirm_authorization(
    wallet_account_id: str,
    asset_id: uuid.UUID = Query(...),
    service: ComplianceService = Depends(get_compliance_service),
):
    approval = await service.confirm_on_chain_authorization(wallet_account_id, asset_id)
    return {"wallet_approval": approval.model_dump(mode="json")}


@router.get("/wallets/{wallet_account_id}/status", response_model=dict)
async def get_wallet_status(
    wallet_account_id: str,
    asset_id: uuid.UUID = Query(...),
    service: ComplianceService = Depends(get_compliance_service),
):
    approval = await service.get_wallet_status(wallet_account_id, asset_id)
    return {
        "wallet_approval_id": str(approval.id),
        "status": approval.status,
        "restriction_reason": approval.restriction_reason,
        "last_verified_at": approval.last_verified_at.isoformat()
        if approval.last_verified_at
        else None,
        "jurisdiction": approval.jurisdiction,
    }


@router.post("/wallets/{wallet_account_id}/restrict", response_model=dict)
async def restrict_wallet(
    wallet_account_id: str,
    body: RestrictWalletRequest,
    service: ComplianceService = Depends(get_compliance_service),
):
    approval, cascaded_freeze = await service.restrict_wallet(wallet_account_id, body)
    return {
        "wallet_approval_id": str(approval.id),
        "status": approval.status,
        "cascaded_asset_freeze": cascaded_freeze,
        "wallet_approval": approval.model_dump(mode="json"),
    }


@router.get("/drift", response_model=dict)
async def list_drift_events(
    resolved: bool | None = Query(default=None),
    service: ComplianceService = Depends(get_compliance_service),
):
    events = await service.list_drift_events(resolved=resolved)
    return {"drift_events": [e.model_dump(mode="json") for e in events]}


@router.post("/drift/scan", response_model=dict)
async def trigger_drift_scan(service: ComplianceService = Depends(get_compliance_service)):
    events = await service.run_drift_detection()
    return {
        "detected_count": len(events),
        "drift_events": [e.model_dump(mode="json") for e in events],
    }


@router.post("/drift/{event_id}/resolve", response_model=dict)
async def resolve_drift(
    event_id: uuid.UUID,
    body: ResolveDriftRequest,
    service: ComplianceService = Depends(get_compliance_service),
):
    event = await service.resolve_drift_event(event_id, body)
    return {"drift_event": event.model_dump(mode="json")}
