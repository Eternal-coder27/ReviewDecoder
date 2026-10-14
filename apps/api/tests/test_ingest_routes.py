"""Offline HTTP tests with fake DB, staging, and task queue."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from reviewpulse_api.core.config import Settings, get_settings
from reviewpulse_api.core.db import get_db
from reviewpulse_api.core.tenancy import get_ingest_tenant_id
from reviewpulse_api.main import app
from reviewpulse_api.models.tables import IngestJob
from reviewpulse_api.services.upload_store import get_upload_store
from reviewpulse_api.workers.ingest import process_upload


class FakeSession:
    def __init__(self) -> None:
        self.job: IngestJob | None = None
        self.visible = True

    def execute(self, _statement: Any, _parameters: Any = None) -> object:
        return object()

    def add(self, job: IngestJob) -> None:
        job.id = 41
        self.job = job

    def flush(self) -> None:
        pass

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def scalar(self, _statement: Any) -> IngestJob | None:
        return self.job if self.visible else None


class FakeStore:
    def __init__(self) -> None:
        self.staged: tuple[int, str, bytes] | None = None

    def put(self, job_id: int, media_type: str, payload: bytes) -> None:
        self.staged = job_id, media_type, payload

    def delete(self, _job_id: int) -> None:
        self.staged = None


ClientFakes = tuple[TestClient, FakeSession, FakeStore, list[tuple[int, int]]]


@pytest.fixture
def client_with_fakes(monkeypatch: pytest.MonkeyPatch) -> Iterator[ClientFakes]:
    session = FakeSession()
    store = FakeStore()
    queued: list[tuple[int, int]] = []
    app.dependency_overrides[get_ingest_tenant_id] = lambda: 7
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_upload_store] = lambda: store
    monkeypatch.setattr(process_upload, "delay", lambda job_id, tenant_id:
                        queued.append((job_id, tenant_id)))
    try:
        with TestClient(app) as client:
            yield client, session, store, queued
    finally:
        app.dependency_overrides.clear()


@pytest.mark.integration
def test_upload_returns_job_id_and_safe_row_errors(
    client_with_fakes: ClientFakes,
) -> None:
    client, session, store, queued = client_with_fakes
    content = b"review_text,rating\nSynthetic,5\nprivate@example.com,9\n"
    response = client.post("/api/v1/ingest/upload?tenant_id=999", content=content,
                           headers={"Content-Type": "text/csv"})
    assert response.status_code == 202
    assert response.json() == {
        "id": 41, "source": "upload", "status": "queued", "received_count": 2,
        "inserted_count": 0, "duplicate_count": 0, "rejected_count": 1,
        "errors": [{"row": 2, "field": "rating", "reason": "invalid value"}],
    }
    assert session.job is not None and session.job.tenant_id == 7
    assert store.staged == (41, "text/csv", content)
    assert queued == [(41, 7)]
    assert "private@example.com" not in response.text


@pytest.mark.integration
def test_job_lookup_and_hidden_cross_tenant_result(
    client_with_fakes: ClientFakes,
) -> None:
    client, session, _, _ = client_with_fakes
    client.post("/api/v1/ingest/upload", content=b"review_text\nSynthetic\n",
                headers={"Content-Type": "text/csv"})
    assert client.get("/api/v1/ingest/jobs/41").json()["id"] == 41
    session.visible = False
    hidden = client.get("/api/v1/ingest/jobs/41")
    assert hidden.status_code == 404
    assert hidden.json()["error"]["code"] == "NOT_FOUND"
    invalid = client.get("/api/v1/ingest/jobs/not-a-number")
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "INVALID_REQUEST"


@pytest.mark.integration
def test_upload_rejects_unsupported_content_type_and_bad_structure(
    client_with_fakes: ClientFakes,
) -> None:
    client, session, _, queued = client_with_fakes
    unsupported = client.post("/api/v1/ingest/upload", content=b"sample",
                              headers={"Content-Type": "text/plain"})
    malformed = client.post("/api/v1/ingest/upload", content=b"{private review",
                            headers={"Content-Type": "application/json"})
    assert unsupported.status_code == 415
    assert malformed.status_code == 400
    assert session.job is None and queued == []
    assert "private review" not in malformed.text


@pytest.mark.integration
def test_upload_is_closed_when_dev_session_is_not_configured() -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(ingest_dev_mode=False)
    try:
        response = TestClient(app).post("/api/v1/ingest/upload", content=b"review_text\nSynthetic",
                                        headers={"Content-Type": "text/csv"})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


@pytest.mark.integration
def test_all_bad_rows_complete_without_a_worker(
    client_with_fakes: ClientFakes,
) -> None:
    client, _, store, queued = client_with_fakes
    response = client.post("/api/v1/ingest/upload", content=b"review_text,rating\nSynthetic,9\n",
                           headers={"Content-Type": "text/csv"})
    assert response.status_code == 202
    assert response.json()["status"] == "completed"
    assert response.json()["rejected_count"] == 1
    assert store.staged is None and queued == []


@pytest.mark.integration
def test_queue_failure_returns_safe_error(
    client_with_fakes: ClientFakes, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, session, store, _ = client_with_fakes

    def fail_queue(_job_id: int, _tenant_id: int) -> None:
        raise RuntimeError("private@example.com")

    monkeypatch.setattr(process_upload, "delay", fail_queue)
    response = client.post("/api/v1/ingest/upload", content=b"review_text\nSynthetic\n",
                           headers={"Content-Type": "text/csv"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "QUEUE_UNAVAILABLE"
    assert "private@example.com" not in response.text
    assert session.job is not None and session.job.status == "failed"
    assert store.staged is None
