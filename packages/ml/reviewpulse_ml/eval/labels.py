"""Validate human sentiment labels without exporting or logging review text."""

import csv
import math
from dataclasses import dataclass
from pathlib import Path

from sklearn.metrics import cohen_kappa_score

from reviewpulse_ml.sentiment.common import LABELS


@dataclass(frozen=True)
class LabeledReview:
    review_id: str
    redacted_text: str
    label: str
    label_a: str
    label_b: str | None


def load_labels(path: Path, *, expected_count: int = 300, expected_double: int = 100,
                require_complete: bool = True) -> list[LabeledReview]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"review_id", "redacted_text", "needs_second_label",
                    "label_a", "label_b", "final_label"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("label sheet is missing required columns")
        rows = list(reader)
    if len(rows) != expected_count:
        raise ValueError(f"label sheet needs {expected_count} rows")
    if len({row["review_id"] for row in rows}) != len(rows):
        raise ValueError("label sheet contains duplicate review IDs")
    if sum(row["needs_second_label"] == "yes" for row in rows) != expected_double:
        raise ValueError(f"label sheet needs {expected_double} double-labeled rows")
    labeled: list[LabeledReview] = []
    for index, row in enumerate(rows, start=2):
        if row["needs_second_label"] not in {"yes", "no"}:
            raise ValueError(f"row {index}: needs_second_label must be yes or no")
        if not row["review_id"] or not row["redacted_text"].strip():
            raise ValueError(f"row {index}: review ID and redacted text are required")
        first, second, final = (row[key].strip().lower()
                                for key in ("label_a", "label_b", "final_label"))
        if require_complete:
            if first not in LABELS or final not in LABELS:
                raise ValueError(f"row {index}: label_a and final_label must be filled")
            if row["needs_second_label"] == "yes" and second not in LABELS:
                raise ValueError(f"row {index}: second label is required")
            if row["needs_second_label"] == "no" and second:
                raise ValueError(f"row {index}: second label must be blank")
        else:
            if any(label and label not in LABELS for label in (first, second, final)):
                raise ValueError(f"row {index}: invalid sentiment label")
        labeled.append(LabeledReview(row["review_id"], row["redacted_text"],
                                     final, first, second or None))
    return labeled


def agreement(rows: list[LabeledReview]) -> dict[str, float | int]:
    paired = [row for row in rows if row.label_b is not None]
    if not paired:
        raise ValueError("no double-labeled rows")
    kappa = float(cohen_kappa_score(
        [row.label_a for row in paired], [row.label_b for row in paired],
        labels=list(LABELS),
    ))
    if not math.isfinite(kappa):
        raise ValueError("Cohen's kappa is undefined for these double labels")
    return {
        "double_labeled_count": len(paired),
        "agreement_rate": sum(row.label_a == row.label_b for row in paired) / len(paired),
        "cohens_kappa": kappa,
    }
