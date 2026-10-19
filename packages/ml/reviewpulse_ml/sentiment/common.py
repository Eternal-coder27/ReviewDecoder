"""Shared sentiment output validation; scores are model signals, not calibrated odds."""

from reviewpulse_ml.interfaces import SentimentResult

LABELS = ("negative", "neutral", "positive")


def result(label: str, score: float, version: str, threshold: float) -> SentimentResult:
    if label not in LABELS:
        raise ValueError("sentiment model returned an unsupported label")
    if not 0.0 <= score <= 1.0:
        raise ValueError("sentiment model returned a score outside 0..1")
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("confidence threshold must be within 0..1")
    return SentimentResult(label, score, score < threshold, version)
