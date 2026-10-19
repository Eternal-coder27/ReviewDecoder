"""Schema-checked sentiment via the budgeted, tenant-scoped LLMClient contract."""

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, Field

from reviewpulse_ml.interfaces import LLMClient, SentimentResult
from reviewpulse_ml.sentiment.common import result


class SentimentJSON(BaseModel):
    label: Literal["positive", "neutral", "negative"]
    score: float = Field(ge=0.0, le=1.0)


class LLMClassifier:
    name = "llm"

    def __init__(
        self, client: LLMClient, *, tenant_id: int, version: str,
        threshold: float = 0.5,
    ) -> None:
        if tenant_id < 1 or not version:
            raise ValueError("tenant and model version are required")
        self.client = client
        self.tenant_id = tenant_id
        self.version = version
        self.threshold = threshold

    def predict(self, texts: Sequence[str]) -> list[SentimentResult]:
        predictions: list[SentimentResult] = []
        for text in texts:
            answer = self.client.complete_json(
                system=(
                    "Classify this app review as positive, neutral, or negative. "
                    "Return JSON with label and score from 0 to 1."
                ),
                user=text,
                schema=SentimentJSON,
                tenant_id=self.tenant_id,
                purpose="sentiment",
            )
            validated = SentimentJSON.model_validate(answer.model_dump())
            predictions.append(result(
                validated.label, validated.score, self.version, self.threshold,
            ))
        return predictions
