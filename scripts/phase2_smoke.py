"""Hosted database smoke check using fictional reviews only."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from reviewpulse_api.core.config import get_settings
from reviewpulse_api.models.tables import Review, Tenant
from reviewpulse_api.services.ingestion import ingest_review
from reviewpulse_api.workers.purge import purge_tenant_raw_text
from reviewpulse_ml.interfaces import NormalizedReview


def main() -> None:
    engine = create_engine(get_settings().database_url)
    now = datetime.now(timezone.utc)
    primary_tenant = 9901
    other_tenant = 9902
    old = now - timedelta(days=31)
    recent = now - timedelta(days=29)
    with Session(engine) as session:
        for tenant_id in (primary_tenant, other_tenant):
            session.execute(insert(Tenant).values(id=tenant_id, name="Synthetic purge tenant")
                            .on_conflict_do_nothing(index_elements=[Tenant.id]))
        for tenant_id, external_id in (
            (primary_tenant, "phase2-old"),
            (primary_tenant, "phase2-recent"),
            (other_tenant, "phase2-other"),
        ):
            ingest_review(
                session, tenant_id,
                NormalizedReview("upload", external_id,
                                 "My name is Mira Sharma; email mira.sharma@example.com."),
            )
            session.execute(update(Review).where(
                Review.tenant_id == tenant_id,
                Review.external_review_id == external_id,
            ).values(created_at=recent if external_id == "phase2-recent" else old))
        session.commit()

    with Session(engine) as session:
        before = session.scalar(select(Review).where(
            Review.tenant_id == primary_tenant,
            Review.external_review_id == "phase2-old",
        ))
        assert before is not None
        assert before.raw_text is not None
        assert before.redacted_text is not None
        assert "Mira Sharma" not in before.redacted_text
        assert "mira.sharma@example.com" not in before.redacted_text
        protected = before.redacted_text
        assert purge_tenant_raw_text(session, primary_tenant, now=now, retention_days=30) == 1
        session.commit()

    with Session(engine) as session:
        rows = {
            review.external_review_id: review for review in session.scalars(
                select(Review).where(Review.tenant_id.in_([primary_tenant, other_tenant])),
            )
        }
        assert rows["phase2-old"].raw_text is None
        assert rows["phase2-old"].redacted_text == protected
        assert rows["phase2-recent"].raw_text is not None
        assert rows["phase2-other"].raw_text is not None
        assert purge_tenant_raw_text(session, primary_tenant, now=now, retention_days=30) == 0
        session.commit()
    print("Phase 2 synthetic redaction, retention, and tenant purge smoke checks passed")


if __name__ == "__main__":
    main()
