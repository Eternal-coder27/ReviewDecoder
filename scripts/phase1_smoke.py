"""Hosted Compose smoke test using synthetic reviews only.

Requires INGEST_DEV_MODE, INGEST_DEV_TOKEN, and INGEST_DEV_TENANT_ID. The script
does not print the token or any review body.
"""

import csv
import io
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.request import Request, urlopen

from sqlalchemy import create_engine, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from reviewpulse_api.models.tables import Review, Tenant

BASE_URL = "http://localhost:8000"


def _request(path: str, *, payload: bytes | None = None) -> dict[str, Any]:
    token = os.environ["INGEST_DEV_TOKEN"]
    headers = {"Authorization": f"Bearer {token}"}
    if payload is not None:
        headers["Content-Type"] = "text/csv"
    request = Request(BASE_URL + path, data=payload, headers=headers,
                      method="POST" if payload is not None else "GET")
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def _csv_reviews(prefix: str, count: int) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["review_text", "rating", "date"])
    for number in range(count):
        writer.writerow([f"Synthetic {prefix} review {number}", 5, "2026-10-14"])
    return output.getvalue().encode("utf-8")


def _complete(job_id: int) -> dict[str, Any]:
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        job = _request(f"/api/v1/ingest/jobs/{job_id}")
        if job["status"] == "completed":
            return job
        if job["status"] == "failed":
            raise AssertionError("synthetic upload job failed")
        time.sleep(1)
    raise TimeoutError("synthetic upload job did not complete")


def _seed_tenant() -> int:
    tenant_id = int(os.environ["INGEST_DEV_TENANT_ID"])
    engine = create_engine(os.environ["DATABASE_URL"])
    with Session(engine) as session:
        session.execute(insert(Tenant).values(id=tenant_id, name="Synthetic CI tenant")
                        .on_conflict_do_nothing(index_elements=[Tenant.id]))
        session.commit()
    return tenant_id


def _review_count(tenant_id: int) -> int:
    engine = create_engine(os.environ["DATABASE_URL"])
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(Review)
                              .where(Review.tenant_id == tenant_id)) or 0


def main() -> None:
    if os.environ.get("INGEST_DEV_MODE", "").lower() != "true":
        raise RuntimeError("development ingestion mode is required")
    tenant_id = _seed_tenant()
    bulk = _csv_reviews("bulk", 12_000)
    first = _request("/api/v1/ingest/upload", payload=bulk)
    assert first["status"] == "queued"
    first_done = _complete(first["id"])
    assert (first_done["received_count"], first_done["inserted_count"],
            first_done["duplicate_count"], first_done["rejected_count"]) == (12_000, 12_000, 0, 0)

    repeated = _request("/api/v1/ingest/upload", payload=bulk)
    repeated_done = _complete(repeated["id"])
    assert (repeated_done["inserted_count"], repeated_done["duplicate_count"]) == (0, 12_000)

    mixed = b"review_text,rating\nSynthetic accepted,4\nSynthetic rejected,99\n"
    mixed_done = _complete(_request("/api/v1/ingest/upload", payload=mixed)["id"])
    assert (mixed_done["received_count"], mixed_done["inserted_count"],
            mixed_done["rejected_count"]) == (2, 1, 1)
    assert mixed_done["errors"] == [{"row": 2, "field": "rating", "reason": "invalid value"}]

    overlap = _csv_reviews("overlap", 100)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = list(pool.map(lambda _: _request("/api/v1/ingest/upload", payload=overlap),
                             range(2)))
    finished = [_complete(job["id"]) for job in jobs]
    assert sum(job["inserted_count"] for job in finished) == 100
    assert sum(job["duplicate_count"] for job in finished) == 100
    assert _review_count(tenant_id) == 12_101
    print("Phase 1 synthetic upload, repeat, bad-row, and overlap smoke checks passed")


if __name__ == "__main__":
    main()
