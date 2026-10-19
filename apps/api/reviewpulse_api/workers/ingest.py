"""Asynchronous, retry-safe processing of staged uploads."""

from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from reviewpulse_api.core.db import get_engine, set_tenant_context
from reviewpulse_api.models.tables import IngestJob
from reviewpulse_api.services.ingestion import ingest_reviews
from reviewpulse_api.services.upload_parser import parse_upload
from reviewpulse_api.services.upload_store import RedisUploadStore, get_upload_store
from reviewpulse_api.workers.celery_app import celery_app


def _open_session() -> Session:
    return Session(get_engine())


def process_staged_upload(
    job_id: int, tenant_id: int, store: RedisUploadStore,
    session_factory: Callable[[], Session] = _open_session,
) -> tuple[int, int] | None:
    """Commit all review rows and job counts together; repeats see a completed job."""
    with session_factory() as session:
        set_tenant_context(session, tenant_id)
        job = session.scalar(
            select(IngestJob).where(
                IngestJob.id == job_id, IngestJob.tenant_id == tenant_id,
            ).with_for_update()
        )
        if job is None:
            return None
        if job.status == "completed":
            store.delete(job_id)
            return job.inserted_count, job.duplicate_count
        staged = store.get(job_id)
        if staged is None:
            job.status = "failed"
            job.errors = [*(job.errors or []),
                          {"row": 0, "field": "upload", "reason": "staged data expired"}]
            session.commit()
            return None
        media_type, payload = staged
        parsed = parse_upload(payload, media_type)
        job.status = "processing"
        inserted, duplicates = ingest_reviews(session, tenant_id, parsed.reviews)
        job.received_count = parsed.received_count
        job.inserted_count = inserted
        job.duplicate_count = duplicates
        job.rejected_count = len(parsed.errors)
        job.errors = [error.as_dict() for error in parsed.errors]
        job.status = "completed"
        session.commit()
    store.delete(job_id)
    return inserted, duplicates


def mark_upload_failed(job_id: int, tenant_id: int) -> None:
    """Store only a generic failure reason; exception text may contain review data."""
    with _open_session() as session:
        set_tenant_context(session, tenant_id)
        job = session.scalar(select(IngestJob).where(
            IngestJob.id == job_id, IngestJob.tenant_id == tenant_id,
        ))
        if job is not None and job.status != "completed":
            job.status = "failed"
            job.errors = [*(job.errors or []),
                          {"row": 0, "field": "upload", "reason": "processing failed"}]
            session.commit()


@celery_app.task(bind=True, name="reviewpulse.process_upload", max_retries=3)
def process_upload(self: object, job_id: int, tenant_id: int) -> None:
    try:
        outcome = process_staged_upload(job_id, tenant_id, get_upload_store())
        if outcome is not None:
            from reviewpulse_api.workers.sentiment import classify_reviews

            classify_reviews.delay(tenant_id)
    except Exception:
        retries = getattr(getattr(self, "request"), "retries")
        if retries >= 3:
            mark_upload_failed(job_id, tenant_id)
            get_upload_store().delete(job_id)
            raise RuntimeError("upload processing failed") from None
        retry = getattr(self, "retry")
        raise retry(exc=RuntimeError("upload processing failed"), countdown=2 ** retries) from None
