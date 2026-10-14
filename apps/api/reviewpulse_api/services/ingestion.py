"""One conflict-safe persistence path for every normalized source."""

from collections.abc import Iterable, Sequence

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from reviewpulse_api.models.tables import Review
from reviewpulse_ml.interfaces import NormalizedReview

INGEST_BATCH_SIZE = 500


def _insert_batch(session: Session, tenant_id: int,
                  reviews: Sequence[NormalizedReview]) -> int:
    """Use one PostgreSQL statement and its unique-index conflict handling."""
    values = [
        {
            "tenant_id": tenant_id,
            "source": review.source,
            "external_review_id": review.external_review_id,
            "rating": review.rating,
            "raw_text": review.raw_text,
            "redacted_text": None,
            "language": review.language,
            "review_date": review.review_date,
            "app_version": review.app_version,
        }
        for review in reviews
    ]
    statement = (
        insert(Review)
        .values(values)
        .on_conflict_do_nothing(
            index_elements=[Review.tenant_id, Review.source, Review.external_review_id],
        )
        .returning(Review.id)
    )
    return len(session.execute(statement).scalars().all())


def ingest_review(session: Session, tenant_id: int, review: NormalizedReview) -> bool:
    """Single-review version of the shared conflict-safe batch insert."""
    return _insert_batch(session, tenant_id, [review]) == 1


def ingest_reviews(
    session: Session, tenant_id: int, reviews: Iterable[NormalizedReview],
    batch_size: int = INGEST_BATCH_SIZE,
) -> tuple[int, int]:
    """Insert bounded batches within the caller's transaction."""
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    inserted = total = 0
    batch: list[NormalizedReview] = []
    for review in reviews:
        total += 1
        batch.append(review)
        if len(batch) >= batch_size:
            inserted += _insert_batch(session, tenant_id, batch)
            batch.clear()
    if batch:
        inserted += _insert_batch(session, tenant_id, batch)
    return inserted, total - inserted
