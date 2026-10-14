"""Shared contracts for source adapters and later processing stages."""

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Protocol, Sequence

from pydantic import BaseModel


@dataclass(frozen=True)
class NormalizedReview:
    source: str
    external_review_id: str
    raw_text: str
    rating: int | None = None
    review_date: datetime | None = None
    app_version: str | None = None
    language: str | None = None


class ReviewSource(Protocol):
    """Upload, Google Play, and Apple adapters implement this contract."""

    def fetch(self, since: datetime | None = None) -> Iterable[NormalizedReview]: ...


@dataclass(frozen=True)
class SentimentResult:
    label: str
    score: float
    is_uncertain: bool
    model_version: str


class SentimentClassifier(Protocol):
    name: str
    version: str

    def predict(self, texts: Sequence[str]) -> list[SentimentResult]: ...


class Redactor(Protocol):
    def redact(self, text: str) -> str: ...


class LLMClient(Protocol):
    def complete_json(
        self, *, system: str, user: str, schema: type[BaseModel],
        tenant_id: int, purpose: str,
    ) -> BaseModel:
        """Validate JSON, retry at most twice, record usage, and enforce tenant budget."""
        ...
