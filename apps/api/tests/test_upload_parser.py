"""Safe, source-neutral parsing without a database, queue, or network."""

import json
from datetime import timezone

import pytest

from reviewpulse_api.services.upload_parser import (
    MAX_UPLOAD_BYTES,
    MAX_UPLOAD_ROWS,
    UploadError,
    parse_upload,
)


@pytest.mark.unit
def test_csv_keeps_good_rows_and_reports_bad_rows_without_content() -> None:
    secret = "private-person@example.com"
    data = (
        "review_text,rating,date,app_version,language\n"
        "Useful,5,2026-10-01,1.2,en\n"
        f"{secret},9,not-a-date,1.2,en\n"
        ",3,,,\n"
    ).encode()
    parsed = parse_upload(data, "text/csv; charset=utf-8")
    assert parsed.received_count == 3
    assert len(parsed.reviews) == 1
    assert parsed.reviews[0].source == "upload"
    assert parsed.reviews[0].review_date is not None
    assert parsed.reviews[0].review_date.tzinfo == timezone.utc
    assert [(error.row, error.field) for error in parsed.errors] == [
        (2, "rating"), (3, "review_text")
    ]
    assert secret not in str(parsed.errors)


@pytest.mark.unit
def test_json_accepts_explicit_id_and_stable_hash_for_missing_id() -> None:
    data = json.dumps({"reviews": [
        {"review_text": "Synthetic text", "external_review_id": "r-1"},
        {"review_text": "Second synthetic text", "rating": 4},
    ]}).encode()
    first = parse_upload(data, "application/json")
    second = parse_upload(data, "application/json")
    assert first.reviews[0].external_review_id == "r-1"
    assert first.reviews[1].external_review_id.startswith("sha256:")
    assert first.reviews[1].external_review_id == second.reviews[1].external_review_id


@pytest.mark.unit
@pytest.mark.parametrize("media_type,data", [
    ("text/csv", b"rating\n5\n"),
    ("application/json", b"{"),
    ("application/json", b"{}"),
    ("text/plain", b"hello"),
    ("application/json", b"[]"),
])
def test_rejects_invalid_upload_structures(media_type: str, data: bytes) -> None:
    with pytest.raises(UploadError):
        parse_upload(data, media_type)


@pytest.mark.unit
def test_enforces_file_and_row_limits() -> None:
    with pytest.raises(UploadError, match="file size"):
        parse_upload(b"x" * (MAX_UPLOAD_BYTES + 1), "text/csv")
    rows = b"review_text\n" + b"synthetic\n" * (MAX_UPLOAD_ROWS + 1)
    with pytest.raises(UploadError, match="row limit"):
        parse_upload(rows, "text/csv")


@pytest.mark.unit
def test_invalid_json_rows_do_not_abort_valid_rows() -> None:
    data = json.dumps(["bad row", {"review_text": "Synthetic", "rating": True},
                       {"review_text": "Good", "date": "2026-01-01"}]).encode()
    parsed = parse_upload(data, "application/json")
    assert len(parsed.reviews) == 1
    assert [(error.row, error.field) for error in parsed.errors] == [(1, "row"), (2, "rating")]


@pytest.mark.unit
def test_accepts_twelve_thousand_synthetic_rows_within_limits() -> None:
    data = b"review_text\n" + b"Synthetic review\n" * 12_000
    parsed = parse_upload(data, "text/csv")
    assert parsed.received_count == 12_000
    assert len(parsed.reviews) == 12_000
    assert parsed.errors == []
