"""Offline contract tests for the shared review shape and deterministic fakes."""

from dataclasses import FrozenInstanceError
from datetime import datetime, timezone
from typing import Iterable

import pytest
from pydantic import BaseModel, ValidationError

from reviewpulse_ml.fakes import FakeLLMClient, FakeRedactor, FakeSentimentClassifier
from reviewpulse_ml.interfaces import (
    LLMClient,
    NormalizedReview,
    Redactor,
    ReviewSource,
    SentimentClassifier,
)


class FixtureSource:
    def fetch(self, since: datetime | None = None) -> Iterable[NormalizedReview]:
        yield NormalizedReview("upload", "example-1", "Synthetic sample", review_date=since)


class ExampleResponse(BaseModel):
    name: str
    supporting_review_ids: list[int]


@pytest.mark.unit
def test_normalized_review_is_immutable_and_source_is_interchangeable() -> None:
    source: ReviewSource = FixtureSource()
    review = next(iter(source.fetch(datetime(2026, 1, 1, tzinfo=timezone.utc))))
    assert review.source == "upload"
    assert review.external_review_id == "example-1"
    with pytest.raises(FrozenInstanceError):
        review.raw_text = "changed"  # type: ignore[misc]


@pytest.mark.unit
def test_fakes_follow_processing_contracts() -> None:
    classifier: SentimentClassifier = FakeSentimentClassifier()
    redactor: Redactor = FakeRedactor({"person@example.com": "[EMAIL]"})
    assert len(classifier.predict(["one", "two"])) == 2
    assert redactor.redact("Hi person@example.com") == "Hi [EMAIL]"


@pytest.mark.unit
def test_fake_llm_validates_the_requested_schema_and_records_scope() -> None:
    fake = FakeLLMClient({"name": "Login", "supporting_review_ids": [7]})
    client: LLMClient = fake
    result = client.complete_json(
        system="fixture", user="fixture", schema=ExampleResponse, tenant_id=4,
        purpose="test-theme",
    )
    assert isinstance(result, ExampleResponse)
    assert fake.calls == [(4, "test-theme")]
    fake.response = {"name": "Login", "supporting_review_ids": ["invalid"]}
    with pytest.raises(ValidationError):
        client.complete_json(
            system="fixture", user="fixture", schema=ExampleResponse, tenant_id=4,
            purpose="test-theme",
        )
