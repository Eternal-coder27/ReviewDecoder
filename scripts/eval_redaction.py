"""Measure exact-span redaction precision and recall on synthetic PII."""

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages" / "ml"))

from reviewpulse_ml.redaction.presidio import PresidioRedactor


def evaluate(source: Path) -> dict[str, Any]:
    redactor = PresidioRedactor()
    true_positive = false_positive = false_negative = cases = 0
    with source.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            text = row["review_text"]
            expected = {
                (entity["type"], entity["start"], entity["end"])
                for entity in json.loads(row["expected_entities"])
            }
            predicted = set(redactor.detect(text))
            true_positive += len(expected & predicted)
            false_positive += len(predicted - expected)
            false_negative += len(expected - predicted)
            cases += 1
    if cases == 0:
        raise ValueError("synthetic evaluation set is empty")
    return {
        "dataset": "synthetic_pii_v1",
        "detector": "presidio-pattern-only-v1",
        "scope": "hand-constructed fictional English reviews with supported formats",
        "cases": cases,
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "precision": true_positive / (true_positive + false_positive)
        if true_positive + false_positive else 0.0,
        "recall": true_positive / (true_positive + false_negative)
        if true_positive + false_negative else 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("eval/data/synthetic_pii.csv"))
    parser.add_argument("--output", type=Path, default=Path("eval/results/redaction.json"))
    args = parser.parse_args()
    results = evaluate(args.input)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote synthetic redaction metrics to {args.output}")


if __name__ == "__main__":
    main()
