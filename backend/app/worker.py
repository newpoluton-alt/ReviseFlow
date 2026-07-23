from __future__ import annotations

import uuid

from celery import Celery

from app.config import Settings, get_settings
from app.database import Database
from app.services.datasets import analyze_dataset
from app.storage import build_storage

settings = get_settings()
celery_app = Celery(
    "reviseflow",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
)
celery_app.conf.update(
    task_always_eager=settings.celery_task_always_eager,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_track_started=True,
    timezone="UTC",
)


@celery_app.task(
    bind=True,
    name="reviseflow.analyze_dataset",
    autoretry_for=(OSError,),
    retry_backoff=True,
    max_retries=3,
)
def analyze_dataset_task(
    self: object,
    dataset_id: str,
    actor: str = "celery-worker",
) -> dict[str, object]:
    """Analyze an uploaded dataset in a worker when async orchestration is enabled."""

    runtime_settings = Settings()
    database = Database(runtime_settings.database_url)
    storage = build_storage(runtime_settings)
    try:
        database.create_schema()
        with database.session_factory() as session:
            proposals = analyze_dataset(
                session,
                storage,
                uuid.UUID(dataset_id),
                actor=actor,
            )
            return {
                "dataset_id": dataset_id,
                "proposal_count": len(proposals),
                "status": "review",
            }
    finally:
        database.dispose()
