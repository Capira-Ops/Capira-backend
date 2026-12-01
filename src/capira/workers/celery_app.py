"""Celery application and beat schedule (15-min compliance drift SLA)."""

from celery import Celery

from capira.config import get_settings

settings = get_settings()

celery_app = Celery(
    "capira_workers",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["capira.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    beat_schedule={
        "compliance-drift-reconciliation-every-15-min": {
            "task": "capira.workers.tasks.run_compliance_drift_scan",
            "schedule": settings.compliance_drift_interval_minutes * 60.0,
        },
    },
)
