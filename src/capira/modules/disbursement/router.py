"""FastAPI router for Module 4 — Disbursement & Queueing Pipeline."""

import uuid

from fastapi import APIRouter, Depends, Query, status

from capira.container import get_disbursement_service
from capira.modules.disbursement.schemas import CreateDisbursementRunRequest
from capira.modules.disbursement.service import DisbursementService

router = APIRouter(
    prefix="/v1/disbursement-runs",
    tags=["Module 4: Disbursement & Queueing Pipeline"],
)


@router.get("", response_model=dict)
async def list_disbursement_runs(
    service: DisbursementService = Depends(get_disbursement_service),
):
    runs = await service.list_runs()
    return {"disbursement_runs": [r.model_dump(mode="json") for r in runs]}


@router.post("", status_code=status.HTTP_201_CREATED, response_model=dict)
async def create_disbursement_run(
    body: CreateDisbursementRunRequest,
    service: DisbursementService = Depends(get_disbursement_service),
):
    run = await service.create_run(body)
    return {
        "disbursement_run_id": str(run.id),
        "total_instructions": run.total_instructions,
        "status": run.status,
        "disbursement_run": run.model_dump(mode="json"),
    }


@router.get("/{run_id}", response_model=dict)
async def get_disbursement_run(
    run_id: uuid.UUID,
    service: DisbursementService = Depends(get_disbursement_service),
):
    run = await service.get_run(run_id)
    return {
        "status": run.status,
        "total_instructions": run.total_instructions,
        "confirmed_count": run.confirmed_count,
        "failed_count": run.failed_count,
        "disbursement_run": run.model_dump(mode="json"),
    }


@router.post("/{run_id}/process", response_model=dict)
async def process_disbursement_run(
    run_id: uuid.UUID,
    service: DisbursementService = Depends(get_disbursement_service),
):
    run = await service.process_run(run_id)
    return {"disbursement_run": run.model_dump(mode="json")}


@router.get("/{run_id}/instructions", response_model=dict)
async def list_instructions(
    run_id: uuid.UUID,
    instruction_status: str | None = Query(default=None, alias="status"),
    service: DisbursementService = Depends(get_disbursement_service),
):
    instructions = await service.list_instructions(run_id, status=instruction_status)
    return {"instructions": [i.model_dump(mode="json") for i in instructions]}


@router.post("/{run_id}/retry-failed", status_code=status.HTTP_202_ACCEPTED, response_model=dict)
async def retry_failed_instructions(
    run_id: uuid.UUID,
    service: DisbursementService = Depends(get_disbursement_service),
):
    retried_count = await service.retry_failed(run_id)
    return {"retried_count": retried_count}


@router.get("/{run_id}/dead-letters", response_model=dict)
async def list_dead_letters(
    run_id: uuid.UUID,
    service: DisbursementService = Depends(get_disbursement_service),
):
    items = await service.list_dead_letters(run_id)
    return {"dead_letters": [d.model_dump(mode="json") for d in items]}
