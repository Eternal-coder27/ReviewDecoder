"""Offline classifier and bake-off contract checks."""

from collections.abc import Sequence
from pathlib import Path

import pytest

from reviewpulse_ml.eval.bakeoff import run_bakeoff, score_classifier, write_results
from reviewpulse_ml.eval.labels import LabeledReview, agreement
from reviewpulse_ml.fakes import FakeLLMClient, FakeSentimentClassifier
from reviewpulse_ml.interfaces import SentimentResult
from reviewpulse_ml.sentiment.finetuned import FinetunedClassifier
from reviewpulse_ml.sentiment.hf_pretrained import HFPretrainedClassifier
from reviewpulse_ml.sentiment.llm import LLMClassifier
from reviewpulse_ml.sentiment.vader import VaderClassifier


@pytest.mark.unit
def test_vader_returns_all_labels_and_marks_low_scores_uncertain() -> None:
    model = VaderClassifier(threshold=0.8)
    results = model.predict(["This app is excellent!", "This is terrible!", "Installed today."])
    assert [result.label for result in results] == ["positive", "negative", "neutral"]
    assert all(0 <= result.score <= 1 for result in results)
    assert all(result.is_uncertain == (result.score < 0.8) for result in results)


@pytest.mark.unit
def test_hf_and_finetuned_use_injected_predictor_without_model_download() -> None:
    def predictor(texts: Sequence[str]) -> list[dict[str, object]]:
        return [{"label": "LABEL_2", "score": 0.7} for _ in texts]

    for model_type in (HFPretrainedClassifier, FinetunedClassifier):
        model = model_type("local-model", version="test-1", threshold=0.8,
                           label_map={"LABEL_2": "positive"}, predictor=predictor)
        result = model.predict(["Redacted example"])[0]
        assert result == SentimentResult("positive", 0.7, True, "test-1")
        assert model.predict([]) == []


@pytest.mark.unit
def test_llm_uses_tenant_scoped_json_client() -> None:
    client = FakeLLMClient({"label": "negative", "score": 0.9})
    model = LLMClassifier(client, tenant_id=7, version="llm-test", threshold=0.8)
    assert model.predict(["[REDACTED] cannot log in"])[0].label == "negative"
    assert client.calls == [(7, "sentiment")]
    with pytest.raises(ValueError):
        LLMClassifier(FakeLLMClient({"label": "angry", "score": 0.9}),
                      tenant_id=7, version="test").predict(["fictional"])


def _rows() -> list[LabeledReview]:
    return [
        LabeledReview("a", "good", "positive", "positive", "positive"),
        LabeledReview("b", "bad", "negative", "negative", "neutral"),
        LabeledReview("c", "okay", "neutral", "neutral", None),
    ]


@pytest.mark.unit
def test_bakeoff_metrics_and_publication_gate(tmp_path: Path) -> None:
    rows = _rows()
    model = FakeSentimentClassifier(SentimentResult("positive", 0.8, False, "fake-v1"))
    metrics = score_classifier(model, rows, total_cost_usd=0.03)
    assert metrics["accuracy"] == pytest.approx(1 / 3)
    assert metrics["confusion_matrix"] == [[0, 0, 1], [0, 0, 1], [0, 0, 1]]
    assert metrics["per_class"]["neutral"]["f1"] == 0
    assert metrics["cost_usd_per_1000_reviews"] == pytest.approx(10)
    assert 0 <= metrics["latency_seconds_per_review"]
    assert agreement(rows)["double_labeled_count"] == 2
    with pytest.raises(ValueError, match="full bake-off"):
        run_bakeoff(rows, [model])
    with pytest.raises(ValueError, match="partial"):
        write_results({"models": [metrics]}, tmp_path / "bakeoff.json",
                      tmp_path / "bakeoff.md")


@pytest.mark.unit
def test_full_synthetic_bakeoff_writes_metrics_without_review_text(tmp_path: Path) -> None:
    rows = _rows()
    models = []
    for name in ("vader", "hf_pretrained", "finetuned", "llm"):
        model = FakeSentimentClassifier(SentimentResult("neutral", 0.6, False, name))
        model.name = name
        model.version = name
        models.append(model)
    report = run_bakeoff(rows, models, measured_cost_usd={"llm": 0.03})
    target = tmp_path / "bakeoff.json"
    write_results(report, target, tmp_path / "bakeoff.md")
    assert len(report["models"]) == 4
    assert "good" not in target.read_text(encoding="utf-8")
    assert "Neutral F1" in (tmp_path / "bakeoff.md").read_text(encoding="utf-8")
