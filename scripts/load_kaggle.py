"""Map common Kaggle Google Play review CSV columns into the upload format.

Keep input and output under eval/data/ when they contain real reviews. This
command transforms files; it does not call the API or print review text.
"""

import argparse
import csv
from pathlib import Path

OUTPUT_FIELDS = (
    "review_text", "rating", "date", "app_version", "language", "external_review_id",
)
COLUMN_CHOICES = {
    "review_text": ("review_text", "content", "review", "Review", "Translated_Review"),
    "rating": ("rating", "score", "Rating"),
    "date": ("date", "at", "review_date", "Date"),
    "app_version": ("app_version", "reviewCreatedVersion", "version"),
    "language": ("language", "lang"),
    "external_review_id": ("external_review_id", "reviewId", "review_id", "id"),
}


def _mapping(headers: list[str]) -> dict[str, str | None]:
    present = set(headers)
    mapping = {target: next((name for name in choices if name in present), None)
               for target, choices in COLUMN_CHOICES.items()}
    if mapping["review_text"] is None:
        raise ValueError("input CSV has no recognized review text column")
    return mapping


def convert(inputs: list[Path], output: Path) -> int:
    """Stream source rows into one normalized CSV; return row count only."""
    output.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with output.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=OUTPUT_FIELDS)
        writer.writeheader()
        for source in inputs:
            with source.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                mapping = _mapping(reader.fieldnames or [])
                for row in reader:
                    writer.writerow({field: row.get(column, "") if column else ""
                                     for field, column in mapping.items()})
                    count += 1
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path, help="Kaggle CSV input files")
    parser.add_argument("--output", type=Path, default=Path("eval/data/upload_ready.csv"))
    args = parser.parse_args()
    count = convert(args.inputs, args.output)
    print(f"Mapped {count} rows to {args.output}")


if __name__ == "__main__":
    main()
