"""Optional Hugging Face inference; no model is loaded at import time."""

from collections.abc import Callable, Mapping, Sequence
from typing import Any, cast

from reviewpulse_ml.interfaces import SentimentResult
from reviewpulse_ml.sentiment.common import result

Predictor = Callable[[Sequence[str]], Sequence[Mapping[str, Any]]]


class HFPretrainedClassifier:
    name = "hf_pretrained"

    def __init__(
        self, model_ref: str, *, version: str, threshold: float = 0.5,
        label_map: Mapping[str, str] | None = None,
        local_files_only: bool = True, predictor: Predictor | None = None,
    ) -> None:
        if not model_ref or not version:
            raise ValueError("model reference and version are required")
        self.model_ref = model_ref
        self.version = version
        self.threshold = threshold
        self.label_map = dict(label_map or {})
        self.local_files_only = local_files_only
        self._predictor = predictor

    def _load_predictor(self) -> Predictor:
        try:
            from transformers import (  # type: ignore[import-not-found]
                AutoModelForSequenceClassification,
                AutoTokenizer,
                pipeline,
            )
        except ImportError as exc:
            raise RuntimeError("install the optional Transformers runtime") from exc
        tokenizer = AutoTokenizer.from_pretrained(
            self.model_ref, local_files_only=self.local_files_only,
        )
        model = AutoModelForSequenceClassification.from_pretrained(
            self.model_ref, local_files_only=self.local_files_only,
        )
        classifier = pipeline("text-classification", model=model, tokenizer=tokenizer)

        def run(texts: Sequence[str]) -> Sequence[Mapping[str, Any]]:
            return cast(Sequence[Mapping[str, Any]], classifier(list(texts), truncation=True))

        return run

    def predict(self, texts: Sequence[str]) -> list[SentimentResult]:
        if not texts:
            return []
        if self._predictor is None:
            self._predictor = self._load_predictor()
        raw = self._predictor(texts)
        if len(raw) != len(texts):
            raise ValueError("sentiment model returned the wrong number of predictions")
        predictions: list[SentimentResult] = []
        for item in raw:
            raw_label = str(item["label"])
            label = self.label_map.get(raw_label, raw_label.lower())
            predictions.append(result(label, float(item["score"]), self.version, self.threshold))
        return predictions
