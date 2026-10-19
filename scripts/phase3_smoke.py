"""Hosted PostgreSQL smoke check for synthetic Phase 3 classification."""

import os
import time

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from reviewpulse_api.models.tables import Review


def main() -> None:
    tenant_id = int(os.environ["INGEST_DEV_TENANT_ID"])
    engine = create_engine(os.environ["DATABASE_URL"])
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        with Session(engine) as session:
            total = session.scalar(select(func.count()).select_from(Review).where(
                Review.tenant_id == tenant_id,
            )) or 0
            classified = session.scalar(select(func.count()).select_from(Review).where(
                Review.tenant_id == tenant_id,
                Review.sentiment_label.is_not(None),
                Review.sentiment_score.is_not(None),
                Review.is_uncertain.is_not(None),
                Review.model_version == "vaderSentiment-3.3.2",
            )) or 0
        if total == 12_101 and classified == total:
            print("Phase 3 synthetic classification persisted labels and model versions")
            return
        time.sleep(2)
    raise TimeoutError("synthetic classification did not finish")


if __name__ == "__main__":
    main()
