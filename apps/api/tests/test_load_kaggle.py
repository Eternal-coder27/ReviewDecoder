"""The dataset mapper works with small synthetic CSV shapes offline."""

import csv
from pathlib import Path

import pytest
from scripts.load_kaggle import convert


@pytest.mark.unit
def test_convert_common_google_play_csv_shapes(tmp_path: Path) -> None:
    first = tmp_path / "play_export.csv"
    first.write_text("reviewId,content,score,at,reviewCreatedVersion\n"
                     "r-1,Synthetic example,5,2026-10-01,1.2\n", encoding="utf-8")
    second = tmp_path / "kaggle_reviews.csv"
    second.write_text("App,Translated_Review,Sentiment\n"
                      "Demo,Synthetic second,Positive\n", encoding="utf-8")
    output = tmp_path / "normalized.csv"
    assert convert([first, second], output) == 2
    with output.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows == [
        {"review_text": "Synthetic example", "rating": "5", "date": "2026-10-01",
         "app_version": "1.2", "language": "", "external_review_id": "r-1"},
        {"review_text": "Synthetic second", "rating": "", "date": "",
         "app_version": "", "language": "", "external_review_id": ""},
    ]


@pytest.mark.unit
def test_convert_rejects_unknown_text_column(tmp_path: Path) -> None:
    source = tmp_path / "unknown.csv"
    source.write_text("unrelated\nvalue\n", encoding="utf-8")
    with pytest.raises(ValueError, match="review text column"):
        convert([source], tmp_path / "out.csv")
