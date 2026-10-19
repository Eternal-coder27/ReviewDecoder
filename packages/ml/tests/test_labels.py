"""Local labeling flow using fictional reviews only."""

import csv
from pathlib import Path

import pytest
from scripts.make_labeling_sheet import make_sheet

from reviewpulse_ml.eval.labels import agreement, load_labels


@pytest.mark.unit
def test_sheet_sampling_and_validation(tmp_path: Path) -> None:
    source = tmp_path / "source.csv"
    sheet = tmp_path / "to_label.csv"
    with source.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["external_review_id", "rating", "review_text"])
        writer.writeheader()
        for rating in range(1, 6):
            for index in range(65):
                writer.writerow({"external_review_id": f"{rating}-{index}", "rating": rating,
                                 "review_text": f"Fictional review {index} for rating {rating}"})
    assert make_sheet(source, sheet) == (300, 100)
    with pytest.raises(FileExistsError, match="already exists"):
        make_sheet(source, sheet)
    with sheet.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 300
    assert {rating: sum(row["rating"] == str(rating) for row in rows)
            for rating in range(1, 6)} == {rating: 60 for rating in range(1, 6)}
    for row in rows:
        label = "negative" if int(row["rating"]) <= 2 else (
            "neutral" if row["rating"] == "3" else "positive"
        )
        row["label_a"] = label
        row["final_label"] = label
        if row["needs_second_label"] == "yes":
            row["label_b"] = label
    with sheet.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    loaded = load_labels(sheet)
    assert len(loaded) == 300
    assert agreement(loaded)["agreement_rate"] == 1
    rows[0]["final_label"] = ""
    with sheet.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    with pytest.raises(ValueError, match="final_label"):
        load_labels(sheet)
