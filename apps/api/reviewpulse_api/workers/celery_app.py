"""Celery worker and beat configuration."""

from celery import Celery

from reviewpulse_api.core.config import get_settings

celery_app = Celery(
    "reviewpulse", broker=get_settings().redis_url,
    include=["reviewpulse_api.workers.ingest", "reviewpulse_api.workers.purge",
             "reviewpulse_api.workers.sentiment"],
)
celery_app.conf.beat_schedule = {
    "purge-expired-raw-reviews-daily": {
        "task": "reviewpulse.purge_raw_reviews",
        "schedule": 24 * 60 * 60,
    },
}
