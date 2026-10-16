"""Synthetic evaluation must use exact expected spans and remain offline."""

from pathlib import Path

import pytest
from scripts.eval_redaction import evaluate
from scripts.generate_synthetic_pii import generate


@pytest.mark.unit
def test_synthetic_evaluation_has_no_planted_misses(tmp_path: Path) -> None:
    source = tmp_path / "synthetic_pii.csv"
    assert generate(source) > 0
    result = evaluate(source)
    assert result["cases"] > 0
    assert result["true_positive"] > 0
    assert result["false_negative"] == 0
    assert 0 <= result["precision"] <= 1
    assert 0 <= result["recall"] <= 1
