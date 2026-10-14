"""Celery application; tasks will be registered in later phases."""

from celery import Celery

from reviewpulse_api.core.config import get_settings

celery_app = Celery(
    "reviewpulse", broker=get_settings().redis_url,
    include=["reviewpulse_api.workers.ingest"],
)
