"""Health endpoint tests requiring no external services."""

import pytest
from fastapi.testclient import TestClient

from reviewpulse_api.main import app


@pytest.mark.unit
def test_health() -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
