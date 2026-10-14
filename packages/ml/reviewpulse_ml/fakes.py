"""Deterministic offline substitutes for tests; never use as production processors."""

from dataclasses import dataclass, field
from typing import Any, Sequence

from pydantic import BaseModel

from reviewpulse_ml.interfaces import SentimentResult


@dataclass
class FakeSentimentClassifier:
    result: SentimentResult = SentimentResult("neutral", 0.5, True, "fake-v1")
    name: str = "fake"
    version: str = "fake-v1"
    seen_texts: list[str] = field(default_factory=list)

    def predict(self, texts: Sequence[str]) -> list[SentimentResult]:
        self.seen_texts.extend(texts)
        return [self.result for _ in texts]


@dataclass
class FakeRedactor:
    replacements: dict[str, str] = field(default_factory=dict)

    def redact(self, text: str) -> str:
        for original, replacement in self.replacements.items():
            text = text.replace(original, replacement)
        return text


@dataclass
class FakeLLMClient:
    response: dict[str, Any]
    calls: list[tuple[int, str]] = field(default_factory=list)

    def complete_json(
        self, *, system: str, user: str, schema: type[BaseModel],
        tenant_id: int, purpose: str,
    ) -> BaseModel:
        self.calls.append((tenant_id, purpose))
        return schema.model_validate(self.response)
