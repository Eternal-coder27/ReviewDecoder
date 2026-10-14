"""Bounded CSV/JSON parsing into the source-neutral review contract."""

import csv
import hashlib
import io
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from reviewpulse_ml.interfaces import NormalizedReview

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_UPLOAD_ROWS = 20_000
MAX_REVIEW_CHARACTERS = 10_000


class UploadError(ValueError):
    """Safe top-level input error; messages must never contain review text."""


@dataclass(frozen=True)
class RowError:
    row: int
    field: str
    reason: str

    def as_dict(self) -> dict[str, int | str]:
        return {"row": self.row, "field": self.field, "reason": self.reason}


@dataclass(frozen=True)
class ParsedUpload:
    reviews: list[NormalizedReview]
    errors: list[RowError]
    received_count: int


def _optional_text(row: dict[str, Any], field: str, maximum: int) -> str | None:
    value = row.get(field)
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value.strip()) > maximum:
        raise UploadError(f"invalid {field}")
    return value.strip() or None


def _rating(row: dict[str, Any]) -> int | None:
    value = row.get("rating")
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not (isinstance(value, int) or
                                       (isinstance(value, str) and value.isdecimal())):
        raise UploadError("invalid rating")
    rating = int(value)
    if not 1 <= rating <= 5:
        raise UploadError("invalid rating")
    return rating


def _date(row: dict[str, Any]) -> datetime | None:
    value = row.get("date")
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise UploadError("invalid date")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise UploadError("invalid date") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _review(row: dict[str, Any]) -> NormalizedReview:
    text = row.get("review_text")
    if not isinstance(text, str) or not text.strip():
        raise UploadError("invalid review_text")
    text = text.strip()
    if len(text) > MAX_REVIEW_CHARACTERS:
        raise UploadError("invalid review_text")
    rating = _rating(row)
    review_date = _date(row)
    app_version = _optional_text(row, "app_version", 100)
    language = _optional_text(row, "language", 32)
    external_id = _optional_text(row, "external_review_id", 255)
    if external_id is None:
        identity = json.dumps(
            [text, rating, review_date.isoformat() if review_date else None,
             app_version, language], ensure_ascii=False, separators=(",", ":"),
        )
        external_id = "sha256:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return NormalizedReview(
        source="upload", external_review_id=external_id, raw_text=text,
        rating=rating, review_date=review_date, app_version=app_version,
        language=language,
    )


def _rows(data: bytes, media_type: str) -> list[Any]:
    try:
        decoded = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise UploadError("upload must use UTF-8") from exc
    if media_type == "text/csv":
        try:
            reader = csv.DictReader(io.StringIO(decoded, newline=""), strict=True)
            if reader.fieldnames is None or "review_text" not in reader.fieldnames:
                raise UploadError("CSV must have a review_text header")
            rows: list[Any] = []
            for row in reader:
                if len(rows) >= MAX_UPLOAD_ROWS:
                    raise UploadError("upload exceeds the row limit")
                rows.append(row)
        except csv.Error as exc:
            raise UploadError("invalid CSV structure") from exc
        return rows
    if media_type == "application/json":
        try:
            parsed = json.loads(decoded)
        except json.JSONDecodeError as exc:
            raise UploadError("invalid JSON structure") from exc
        if isinstance(parsed, dict):
            parsed = parsed.get("reviews")
        if not isinstance(parsed, list):
            raise UploadError("JSON must be an array or an object with a reviews array")
        if len(parsed) > MAX_UPLOAD_ROWS:
            raise UploadError("upload exceeds the row limit")
        return parsed
    raise UploadError("content type must be text/csv or application/json")


def parse_upload(data: bytes, media_type: str) -> ParsedUpload:
    """Validate bounded input without reflecting any review value in errors."""
    if not data:
        raise UploadError("upload is empty")
    if len(data) > MAX_UPLOAD_BYTES:
        raise UploadError("upload exceeds the file size limit")
    rows = _rows(data, media_type.split(";", 1)[0].strip().lower())
    if not rows:
        raise UploadError("upload contains no rows")
    if len(rows) > MAX_UPLOAD_ROWS:
        raise UploadError("upload exceeds the row limit")
    reviews: list[NormalizedReview] = []
    errors: list[RowError] = []
    for number, row in enumerate(rows, start=1):
        if not isinstance(row, dict) or None in row:
            errors.append(RowError(number, "row", "invalid structure"))
            continue
        try:
            reviews.append(_review(row))
        except UploadError as exc:
            field = str(exc).removeprefix("invalid ")
            errors.append(RowError(number, field, "invalid value"))
    return ParsedUpload(reviews=reviews, errors=errors, received_count=len(rows))
