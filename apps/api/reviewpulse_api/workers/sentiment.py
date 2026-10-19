"""Tenant-scoped, retry-safe classification of already redacted reviews."""

from collections.abc import Callable
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from reviewpulse_api.core.config import get_settings
from reviewpulse_api.core.db import get_engine, set_tenant_context
from reviewpulse_api.models.tables import Review
from reviewpulse_api.services.sentiment import production_classifier
from reviewpulse_api.workers.celery_app import celery_app
from reviewpulse_ml.interfaces import SentimentClassifier


def _open_session() -> Session:
    return Session(get_engine())


def classify_pending_reviews(
    session: Session, tenant_id: int, classifier: SentimentClassifier, *, batch_size: int = 100,
) -> int:
    """Lock and score one batch; caller commits so retry never re-scores committed rows."""
    if batch_size < 1:
        raise ValueError("batch size must be positive")
    set_tenant_context(session, tenant_id)
    reviews = list(session.scalars(
        select(Review).where(
            Review.tenant_id == tenant_id,
            Review.redacted_text.is_not(None),
            Review.sentiment_label.is_(None),
        ).order_by(Review.id).limit(batch_size).with_for_update(skip_locked=True)
    ))
    if not reviews:
        return 0
    texts = [review.redacted_text for review in reviews]
    if any(text is None for text in texts):
        raise RuntimeError("only redacted reviews may be classified")
    results = classifier.predict([text for text in texts if text is not None])
    if len(results) != len(reviews):
        raise ValueError("classifier returned the wrong number of results")
    for review, result in zip(reviews, results, strict=True):
        review.sentiment_label = result.label
        review.sentiment_score = Decimal(str(result.score))
        review.is_uncertain = result.is_uncertain
        review.model_version = result.model_version
    return len(reviews)


def classify_tenant(tenant_id: int, *, session_factory: Callable[[], Session] = _open_session,
                    classifier: SentimentClassifier | None = None) -> int:
    """Process until no unlocked pending rows remain; each batch commits separately."""
    model = classifier or production_classifier(get_settings(), tenant_id=tenant_id)
    total = 0
    while True:
        with session_factory() as session:
            count = classify_pending_reviews(session, tenant_id, model)
            session.commit()
        total += count
        if count == 0:
            return total


@celery_app.task(bind=True, name="reviewpulse.classify_reviews", max_retries=3)
def classify_reviews(self: object, tenant_id: int) -> None:
    """Only tenant ID is queued; text is loaded from the database under RLS."""
    try:
        classify_tenant(tenant_id)
    except Exception:
        retries = getattr(getattr(self, "request"), "retries")
        if retries >= 3:
            raise RuntimeError("sentiment classification failed") from None
        retry = getattr(self, "retry")
        raise retry(exc=RuntimeError("sentiment classification failed"),
                    countdown=2 ** retries) from None
