"""Versioned ingestion endpoints; tenant identity comes from a development session."""

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from reviewpulse_api.core.db import get_db, set_tenant_context
from reviewpulse_api.core.errors import ApiError
from reviewpulse_api.core.tenancy import get_ingest_tenant_id
from reviewpulse_api.models.tables import IngestJob
from reviewpulse_api.services.upload_parser import MAX_UPLOAD_BYTES, UploadError, parse_upload
from reviewpulse_api.services.upload_store import RedisUploadStore, get_upload_store
from reviewpulse_api.workers.ingest import process_upload

router = APIRouter(prefix="/api/v1/ingest", tags=["ingest"])


class JobStatusResponse(BaseModel):
    id: int
    source: str
    status: str
    received_count: int
    inserted_count: int
    duplicate_count: int
    rejected_count: int
    errors: list[dict[str, Any]]


def _response(job: IngestJob) -> JobStatusResponse:
    return JobStatusResponse(
        id=job.id, source=job.source, status=job.status,
        received_count=job.received_count, inserted_count=job.inserted_count,
        duplicate_count=job.duplicate_count, rejected_count=job.rejected_count,
        errors=job.errors or [],
    )


async def _bounded_body(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_UPLOAD_BYTES:
            raise ApiError(413, "UPLOAD_TOO_LARGE", "Upload exceeds the file size limit")
    return bytes(body)


def _mark_submission_failed(session: Session, tenant_id: int, job_id: int) -> None:
    set_tenant_context(session, tenant_id)
    job = session.scalar(select(IngestJob).where(
        IngestJob.id == job_id, IngestJob.tenant_id == tenant_id,
    ))
    if job is not None:
        job.status = "failed"
        job.errors = [*(job.errors or []),
                      {"row": 0, "field": "upload", "reason": "queue unavailable"}]
        session.commit()


@router.post(
    "/upload", status_code=202, response_model=JobStatusResponse,
    summary="Submit a bounded CSV or JSON review upload",
    openapi_extra={"requestBody": {"required": True, "content": {
        "text/csv": {"schema": {"type": "string", "format": "binary"}},
        "application/json": {"schema": {"oneOf": [
            {"type": "array", "items": {"type": "object"}},
            {"type": "object", "properties": {"reviews": {
                "type": "array", "items": {"type": "object"},
            }}},
        ]}},
    }}},
)
async def upload_reviews(
    request: Request,
    tenant_id: int = Depends(get_ingest_tenant_id),
    session: Session = Depends(get_db),
    store: RedisUploadStore = Depends(get_upload_store),
) -> JobStatusResponse:
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type not in ("text/csv", "application/json"):
        raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "Use text/csv or application/json")
    payload = await _bounded_body(request)
    try:
        parsed = parse_upload(payload, media_type)
    except UploadError as exc:
        status = 413 if "limit" in str(exc) else 400
        raise ApiError(status, "INVALID_UPLOAD", str(exc)) from None

    set_tenant_context(session, tenant_id)
    job = IngestJob(
        tenant_id=tenant_id, source="upload",
        status="queued" if parsed.reviews else "completed",
        received_count=parsed.received_count, inserted_count=0, duplicate_count=0,
        rejected_count=len(parsed.errors),
        errors=[error.as_dict() for error in parsed.errors],
    )
    session.add(job)
    session.flush()
    job_id = job.id
    accepted = _response(job)
    session.commit()
    if parsed.reviews:
        staged = False
        try:
            store.put(job_id, media_type, payload)
            staged = True
            process_upload.delay(job_id, tenant_id)
        except Exception:
            if staged:
                try:
                    store.delete(job_id)
                except Exception:
                    pass  # The Redis TTL still limits this transient payload.
            try:
                _mark_submission_failed(session, tenant_id, job_id)
            except Exception:
                session.rollback()
            raise ApiError(503, "QUEUE_UNAVAILABLE", "Upload queue is unavailable") from None
    return accepted


@router.get("/jobs/{job_id}", response_model=JobStatusResponse)
def get_ingest_job(
    job_id: int,
    tenant_id: int = Depends(get_ingest_tenant_id),
    session: Session = Depends(get_db),
) -> JobStatusResponse:
    set_tenant_context(session, tenant_id)
    job = session.scalar(select(IngestJob).where(
        IngestJob.id == job_id, IngestJob.tenant_id == tenant_id,
    ))
    if job is None:
        raise ApiError(404, "NOT_FOUND", "Ingest job not found")
    return _response(job)
