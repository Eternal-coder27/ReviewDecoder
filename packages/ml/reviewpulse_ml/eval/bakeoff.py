"""Measure real labeled holdout predictions; never include review text in results."""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from time import perf_counter
from typing import Any

from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support

from reviewpulse_ml.eval.labels import LabeledReview, agreement
from reviewpulse_ml.interfaces import SentimentClassifier
from reviewpulse_ml.sentiment.common import LABELS

REQUIRED_CLASSIFIERS = frozenset({"vader", "hf_pretrained", "finetuned", "llm"})


def score_classifier(classifier: SentimentClassifier, rows: Sequence[LabeledReview], *,
                     total_cost_usd: float | None = None) -> dict[str, Any]:
    if not rows:
        raise ValueError("cannot score an empty holdout")
    if any(row.label not in LABELS for row in rows):
        raise ValueError("holdout has incomplete or invalid final labels")
    start = perf_counter()
    predictions = classifier.predict([row.redacted_text for row in rows])
    elapsed = perf_counter() - start
    if len(predictions) != len(rows):
        raise ValueError("classifier returned the wrong number of predictions")
    actual = [row.label for row in rows]
    predicted = [result.label for result in predictions]
    if any(label not in LABELS for label in predicted):
        raise ValueError("classifier returned an invalid label")
    precision, recall, f1, support = precision_recall_fscore_support(
        actual, predicted, labels=list(LABELS), zero_division=0,
    )
    return {
        "name": classifier.name,
        "model_version": classifier.version,
        "sample_count": len(rows),
        "accuracy": float(accuracy_score(actual, predicted)),
        "macro_f1": float(sum(f1) / len(LABELS)),
        "per_class": {
            label: {"precision": float(precision[i]), "recall": float(recall[i]),
                    "f1": float(f1[i]), "support": int(support[i])}
            for i, label in enumerate(LABELS)
        },
        "confusion_labels": list(LABELS),
        "confusion_matrix": confusion_matrix(
            actual, predicted, labels=list(LABELS),
        ).tolist(),
        "latency_seconds_per_review": elapsed / len(rows),
        "uncertain_count": sum(result.is_uncertain for result in predictions),
        "cost_usd_per_1000_reviews": (
            total_cost_usd * 1000 / len(rows) if total_cost_usd is not None else None
        ),
    }


def run_bakeoff(rows: Sequence[LabeledReview], classifiers: Sequence[SentimentClassifier], *,
                measured_cost_usd: Mapping[str, float] | None = None,
                require_all: bool = True) -> dict[str, Any]:
    names = [classifier.name for classifier in classifiers]
    if len(set(names)) != len(names):
        raise ValueError("classifiers must have unique names")
    if require_all and set(names) != REQUIRED_CLASSIFIERS:
        raise ValueError("full bake-off needs VADER, pretrained, fine-tuned, and LLM")
    costs = measured_cost_usd or {}
    return {
        "holdout_count": len(rows),
        "label_agreement": agreement(list(rows)),
        "models": [score_classifier(classifier, rows,
                                    total_cost_usd=costs.get(classifier.name))
                   for classifier in classifiers],
        "cost_note": "Null means no measured cost was supplied; never assume zero.",
    }


def write_results(results: dict[str, Any], json_path: Path, markdown_path: Path) -> None:
    names = {model["name"] for model in results["models"]}
    if names != REQUIRED_CLASSIFIERS:
        raise ValueError("refusing to publish partial bake-off results")
    llm_result = next(model for model in results["models"] if model["name"] == "llm")
    if llm_result["cost_usd_per_1000_reviews"] is None:
        raise ValueError("refusing to publish LLM results without measured cost")
    lines = ["# Sentiment model bake-off", "",
             f"Holdout: {results['holdout_count']} human-labeled reviews. ",
             f"Double-label Cohen's kappa: {results['label_agreement']['cohens_kappa']:.3f}.",
             "", "| Model | Version | Accuracy | Macro-F1 | Neutral F1 | "
             "Latency s/review | USD/1,000 |",
             "|---|---|---:|---:|---:|---:|---:|"]
    for model in results["models"]:
        cost = model["cost_usd_per_1000_reviews"]
        lines.append(
            f"| {model['name']} | {model['model_version']} | {model['accuracy']:.3f} "
            f"| {model['macro_f1']:.3f} | {model['per_class']['neutral']['f1']:.3f} "
            f"| {model['latency_seconds_per_review']:.4f} "
            f"| {cost:.4f} |" if cost is not None else
            f"| {model['name']} | {model['model_version']} | {model['accuracy']:.3f} "
            f"| {model['macro_f1']:.3f} | {model['per_class']['neutral']['f1']:.3f} "
            f"| {model['latency_seconds_per_review']:.4f} | TBD (measured usage needed) |"
        )
    lines += ["", "Confusion matrices and per-class precision/recall are in the JSON file.",
              "Latency depends on the evaluation hardware and batch size.", ""]
    json_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    markdown_path.write_text("\n".join(lines), encoding="utf-8")
