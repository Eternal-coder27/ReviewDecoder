"""Offline worker tests for job state and short-lived payload handling."""

from typing import Any

import pytest

from reviewpulse_api.models.tables import IngestJob
from reviewpulse_api.services.upload_store import RedisUploadStore
from reviewpulse_api.workers import ingest as worker_ingest


class FakeRedis:
    def __init__(self) -> None:
        self.items: dict[str, bytes] = {}
        self.ttl: int | None = None

    def setex(self, key: str, ttl: int, value: bytes) -> None:
        self.items[key] = value
        self.ttl = ttl

    def get(self, key: str) -> bytes | None:
        return self.items.get(key)

    def delete(self, key: str) -> None:
        self.items.pop(key, None)


class FakeSession:
    def __init__(self, job: IngestJob) -> None:
        self.job = job
        self.commits = 0

    def __enter__(self) -> "FakeSession":
        return self

    def __exit__(self, *_args: Any) -> None:
        pass

    def execute(self, _statement: Any, _parameters: Any = None) -> object:
        return object()

    def scalar(self, _statement: Any) -> IngestJob:
        return self.job

    def flush(self) -> None:
        pass

    def commit(self) -> None:
        self.commits += 1


@pytest.mark.integration
def test_worker_completes_job_and_repeat_delivery_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = FakeRedis()
    store = RedisUploadStore(redis)  # type: ignore[arg-type]
    store.put(11, "text/csv", b"review_text\nSynthetic\n")
    job = IngestJob(id=11, tenant_id=7, source="upload", status="queued",
                    received_count=1, inserted_count=0, duplicate_count=0,
                    rejected_count=0, errors=[])
    session = FakeSession(job)
    calls = []

    def fake_ingest(_session: Any, tenant_id: int, reviews: Any) -> tuple[int, int]:
        calls.append((tenant_id, [review.external_review_id for review in reviews]))
        return 1, 0

    monkeypatch.setattr(worker_ingest, "ingest_reviews", fake_ingest)
    first = worker_ingest.process_staged_upload(11, 7, store, lambda: session)  # type: ignore[arg-type]
    second = worker_ingest.process_staged_upload(11, 7, store, lambda: session)  # type: ignore[arg-type]
    assert first == second == (1, 0)
    assert len(calls) == 1
    assert session.commits == 1
    assert job.status == "completed"
    assert store.get(11) is None


@pytest.mark.integration
def test_expired_staging_marks_job_failed_without_review_text() -> None:
    store = RedisUploadStore(FakeRedis())  # type: ignore[arg-type]
    job = IngestJob(id=12, tenant_id=7, source="upload", status="queued",
                    received_count=1, inserted_count=0, duplicate_count=0,
                    rejected_count=0, errors=[])
    session = FakeSession(job)
    assert worker_ingest.process_staged_upload(12, 7, store,
                                               lambda: session) is None  # type: ignore[arg-type]
    assert job.status == "failed"
    assert job.errors == [{"row": 0, "field": "upload", "reason": "staged data expired"}]
