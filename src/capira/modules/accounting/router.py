"""FastAPI router for Module 5 — Financial Accounting & Reporting Core."""

import uuid

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse

from capira.container import get_accounting_service
from capira.modules.accounting.schemas import ReconcileRequest
from capira.modules.accounting.service import AccountingService

router = APIRouter(
    prefix="/v1/accounting",
    tags=["Module 5: Financial Accounting & Reporting Core"],
)


@router.get("/journal", response_model=dict)
async def get_journal(
    source_module: str | None = Query(default=None),
    source_reference_id: uuid.UUID | None = Query(default=None),
    asset_code: str | None = Query(default=None),
    service: AccountingService = Depends(get_accounting_service),
):
    entries = await service.list_journal_entries(
        source_module=source_module,
        source_reference_id=source_reference_id,
        asset_code=asset_code,
    )
    return {"entries": [e.model_dump(mode="json") for e in entries]}


@router.get("/tax-withholding", response_model=dict)
async def list_tax_withholding(
    service: AccountingService = Depends(get_accounting_service),
):
    records = await service.list_tax_withholdings()
    return {"records": [r.model_dump(mode="json") for r in records]}


@router.post("/reconcile", response_model=dict)
async def reconcile_corporate_action(
    body: ReconcileRequest,
    service: AccountingService = Depends(get_accounting_service),
):
    report = await service.reconcile_corporate_action(body.corporate_action_id)
    return {"reconciliation_report": report.model_dump(mode="json")}


@router.get("/reconciliations", response_model=dict)
async def list_reconciliations(
    corporate_action_id: uuid.UUID | None = Query(default=None),
    service: AccountingService = Depends(get_accounting_service),
):
    reports = await service.list_reconciliation_reports(corporate_action_id=corporate_action_id)
    return {"reconciliation_reports": [r.model_dump(mode="json") for r in reports]}


@router.get("/performance", response_model=dict)
async def get_performance_report(
    asset_id: uuid.UUID = Query(...),
    service: AccountingService = Depends(get_accounting_service),
):
    report = await service.generate_performance_report(asset_id)
    return {"performance_report": report.model_dump(mode="json")}


@router.get("/export")
async def export_accounting_data(
    asset_id: uuid.UUID | None = Query(default=None),
    export_format: str = Query(default="csv", alias="format"),
    service: AccountingService = Depends(get_accounting_service),
):
    if export_format == "csv":
        csv_body = await service.export_journal_csv(asset_id=asset_id)
        return PlainTextResponse(
            content=csv_body,
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="capira_journal_export.csv"'},
        )
    entries = await service.list_journal_entries()
    return {"entries": [e.model_dump(mode="json") for e in entries]}
