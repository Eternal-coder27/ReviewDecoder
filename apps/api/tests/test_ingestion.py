"""Conflict-safe insert and bounded batches without external services."""

from typing import Any

import pytest
from sqlalchemy.dialects import postgresql

from reviewpulse_api.services.ingestion import ingest_review, ingest_reviews
from reviewpulse_ml.interfaces import NormalizedReview


class FakeResult:
    def __init__(self, identities: list[int]) -> None:
        self.identities = identities

    def scalars(self) -> "FakeResult":
        return self

    def all(self) -> list[int]:
        return self.identities


class FakeSession:
    def __init__(self, identities: list[list[int]]) -> None:
        self.identities = iter(identities)
        self.statements: list[Any] = []

    def execute(self, statement: Any) -> FakeResult:
        self.statements.append(statement)
        return FakeResult(next(self.identities))


@pytest.mark.unit
def test_shared_insert_uses_database_conflict_handling() -> None:
    session = FakeSession([[5], []])
    review = NormalizedReview("upload", "r-1", "Synthetic example")
    assert ingest_review(session, 9, review) is True  # type: ignore[arg-type]
    assert ingest_review(session, 9, review) is False  # type: ignore[arg-type]
    sql = str(session.statements[0].compile(dialect=postgresql.dialect()))
    assert "ON CONFLICT (tenant_id, source, external_review_id) DO NOTHING" in sql
    assert "RETURNING reviews.id" in sql
    assert 9 in session.statements[0].compile().params.values()


@pytest.mark.unit
def test_batch_counts_insertions_and_duplicates() -> None:
    session = FakeSession([[1], [3]])
    reviews = [NormalizedReview("upload", f"r-{index}", f"Synthetic {index}")
               for index in range(3)]
    assert ingest_reviews(session, 9, reviews, batch_size=2) == (2, 1)  # type: ignore[arg-type]
    assert len(session.statements) == 2
