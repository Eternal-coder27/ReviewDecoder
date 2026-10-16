"""Offline checks for retention cutoff, tenant scope, and Beat registration."""

from datetime import datetime, timezone
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql

from reviewpulse_api.workers.celery_app import celery_app
from reviewpulse_api.workers.purge import purge_tenant_raw_text


class FakeResult:
    rowcount = 2


class FakeSession:
    def __init__(self) -> None:
        self.statements: list[Any] = []

    def execute(self, statement: Any, _parameters: Any = None) -> FakeResult:
        self.statements.append(statement)
        return FakeResult()


@pytest.mark.unit
def test_purge_filters_by_tenant_age_and_present_raw_text() -> None:
    session = FakeSession()
    now = datetime(2026, 10, 16, tzinfo=timezone.utc)
    count = purge_tenant_raw_text(session, 7, now=now,
                                  retention_days=30)  # type: ignore[arg-type]
    assert count == 2
    assert len(session.statements) == 2
    statement = session.statements[1]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "reviews.tenant_id =" in sql
    assert "reviews.raw_text IS NOT NULL" in sql
    assert "reviews.created_at <" in sql
    assert statement.compile().params["created_at_1"] == datetime(
        2026, 9, 16, tzinfo=timezone.utc,
    )
    assert statement.compile().params["raw_text"] is None


@pytest.mark.unit
def test_purge_rejects_invalid_retention_inputs() -> None:
    session = FakeSession()
    with pytest.raises(ValueError, match="timezone-aware"):
        purge_tenant_raw_text(session, 7, now=datetime(2026, 10, 16),
                              retention_days=30)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="positive"):
        purge_tenant_raw_text(session, 7, now=datetime.now(timezone.utc),
                              retention_days=0)  # type: ignore[arg-type]
    assert session.statements == []


@pytest.mark.unit
def test_purge_is_scheduled_daily() -> None:
    schedule = celery_app.conf.beat_schedule["purge-expired-raw-reviews-daily"]
    assert schedule["task"] == "reviewpulse.purge_raw_reviews"
    assert schedule["schedule"] == 24 * 60 * 60
