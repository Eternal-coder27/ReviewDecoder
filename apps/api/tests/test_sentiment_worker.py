"""Offline checks for tenant filtering and redacted-only classification."""

from typing import Any

import pytest
from sqlalchemy.dialects import postgresql

from reviewpulse_api.core.config import Settings
from reviewpulse_api.models.tables import Review
from reviewpulse_api.services.sentiment import production_classifier
from reviewpulse_api.workers.sentiment import classify_pending_reviews
from reviewpulse_ml.fakes import FakeSentimentClassifier
from reviewpulse_ml.interfaces import SentimentResult
from reviewpulse_ml.sentiment.vader import VaderClassifier


class FakeSession:
    def __init__(self, reviews: list[Review]) -> None:
        self.reviews = reviews
        self.statements: list[Any] = []

    def execute(self, statement: Any, _parameters: Any = None) -> object:
        self.statements.append(statement)
        return object()

    def scalars(self, statement: Any) -> list[Review]:
        self.statements.append(statement)
        return self.reviews


@pytest.mark.unit
def test_worker_sends_only_redacted_text_and_persists_version() -> None:
    review = Review(id=3, tenant_id=7, source="upload", external_review_id="example",
                    raw_text="private value", redacted_text="[REDACTED] cannot log in")
    session = FakeSession([review])
    model = FakeSentimentClassifier(SentimentResult("negative", 0.75, True, "fake-v1"))
    count = classify_pending_reviews(session, 7, model)  # type: ignore[arg-type]
    assert count == 1
    assert model.seen_texts == ["[REDACTED] cannot log in"]
    assert review.sentiment_label == "negative"
    assert str(review.sentiment_score) == "0.75"
    assert review.is_uncertain is True
    assert review.model_version == "fake-v1"
    sql = str(session.statements[1].compile(dialect=postgresql.dialect()))
    assert "reviews.tenant_id =" in sql
    assert "reviews.redacted_text IS NOT NULL" in sql
    assert "reviews.sentiment_label IS NULL" in sql
    assert "SKIP LOCKED" in sql


@pytest.mark.unit
def test_production_classifier_is_explicitly_configured() -> None:
    settings = Settings(_env_file=None, sentiment_confidence_threshold=0.8)
    model = production_classifier(settings, tenant_id=7)
    assert isinstance(model, VaderClassifier)
    assert model.threshold == 0.8
    with pytest.raises(ValueError, match="model reference"):
        production_classifier(Settings(_env_file=None, sentiment_model="finetuned",
                                       sentiment_model_version="v1"), tenant_id=7)
