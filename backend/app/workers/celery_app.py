from celery import Celery
from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "doc_intel_worker",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_soft_time_limit=1800,
    task_time_limit=1900,
    task_always_eager=settings.run_tasks_eager,
)
