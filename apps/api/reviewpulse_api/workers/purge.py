"""Tenant-scoped, idempotent raw-review retention cleanup."""

from datetime import datetime, timedelta, timezone
from typing import Any, cast

from sqlalchemy import Update, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from reviewpulse_api.core.config import get_settings
from reviewpulse_api.core.db import get_engine, set_tenant_context
from reviewpulse_api.models.tables import Review, Tenant
from reviewpulse_api.workers.celery_app import celery_app


def expired_raw_text_statement(tenant_id: int, cutoff: datetime) -> Update:
    """Never clear already-purged rows or another tenant's reviews."""
    return (
        update(Review)
        .where(
            Review.tenant_id == tenant_id,
            Review.raw_text.is_not(None),
            Review.created_at < cutoff,
        )
        .values(raw_text=None)
    )


def purge_tenant_raw_text(
    session: Session, tenant_id: int, *, now: datetime, retention_days: int,
) -> int:
    """Purge one tenant; caller commits the transaction."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if retention_days < 1:
        raise ValueError("retention_days must be positive")
    set_tenant_context(session, tenant_id)
    cutoff = now.astimezone(timezone.utc) - timedelta(days=retention_days)
    result = cast(CursorResult[Any], session.execute(expired_raw_text_statement(tenant_id, cutoff)))
    return result.rowcount or 0


def purge_all_tenants(*, now: datetime | None = None) -> int:
    """Use a separate tenant-scoped transaction for each tenant."""
    current = now or datetime.now(timezone.utc)
    engine = get_engine()
    with Session(engine) as session:
        tenant_ids = list(session.scalars(select(Tenant.id)))
    purged = 0
    for tenant_id in tenant_ids:
        with Session(engine) as session:
            purged += purge_tenant_raw_text(
                session, tenant_id, now=current,
                retention_days=get_settings().raw_text_retention_days,
            )
            session.commit()
    return purged


@celery_app.task(bind=True, name="reviewpulse.purge_raw_reviews", max_retries=3)
def purge_raw_reviews(self: object) -> None:
    """Scheduled job; never log or return review content."""
    try:
        purge_all_tenants()
    except Exception:
        retries = getattr(getattr(self, "request"), "retries")
        if retries >= 3:
            raise RuntimeError("raw-review purge failed") from None
        retry = getattr(self, "retry")
        raise retry(exc=RuntimeError("raw-review purge failed"), countdown=2 ** retries) from None
