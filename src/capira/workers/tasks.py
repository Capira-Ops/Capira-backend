"""Async Celery task definitions for Disbursement Pipeline & Compliance Drift Detection."""

import asyncio
import uuid

from capira.container import build_services, create_runtime
from capira.database import init_db
from capira.workers.celery_app import celery_app


async def _execute_disbursement_run(run_id_str: str) -> dict:
    runtime = create_runtime()
    await init_db(runtime.engine)
    try:
        async with runtime.session_factory() as session:
            _, _, _, disbursement_svc, _ = build_services(session, runtime)
            result = await disbursement_svc.process_run(uuid.UUID(run_id_str))
            return result.model_dump(mode="json")
    finally:
        await runtime.engine.dispose()


async def _execute_drift_scan() -> dict:
    runtime = create_runtime()
    await init_db(runtime.engine)
    try:
        async with runtime.session_factory() as session:
            _, compliance_svc, _, _, _ = build_services(session, runtime)
            events = await compliance_svc.run_drift_detection()
            return {"detected_count": len(events)}
    finally:
        await runtime.engine.dispose()


@celery_app.task(name="capira.workers.tasks.process_disbursement_run", bind=True, max_retries=3)
def process_disbursement_run_task(self, run_id: str) -> dict:
    return asyncio.run(_execute_disbursement_run(run_id))


@celery_app.task(name="capira.workers.tasks.run_compliance_drift_scan")
def run_compliance_drift_scan_task() -> dict:
    return asyncio.run(_execute_drift_scan())
