"""Create a local, private sentiment labeling sheet from mapped upload CSV."""

import argparse
import csv
import hashlib
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages" / "ml"))

from reviewpulse_ml.redaction.presidio import PresidioRedactor

FIELDNAMES = ("review_id", "rating", "redacted_text", "needs_second_label",
              "label_a", "label_b", "final_label")


def make_sheet(source: Path, destination: Path, *, seed: int = 2026) -> tuple[int, int]:
    """Sample 60 per star rating; flag 20 per rating for independent second labels."""
    if source.resolve() == destination.resolve():
        raise ValueError("source and destination must differ")
    if destination.exists():
        raise FileExistsError("label sheet already exists; keep completed labels safe")
    groups: dict[int, list[dict[str, str]]] = {rating: [] for rating in range(1, 6)}
    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or not {"review_text", "rating"}.issubset(reader.fieldnames):
            raise ValueError("source needs review_text and rating columns")
        for row in reader:
            try:
                rating = int(row.get("rating", ""))
            except (ValueError, TypeError):
                continue
            text = row.get("review_text", "")
            if rating in groups and text and text.strip():
                groups[rating].append(row)
    if any(len(group) < 60 for group in groups.values()):
        raise ValueError("need at least 60 nonempty reviews for every rating from 1 to 5")
    rng = random.Random(seed)
    sampled = [row for rating in range(1, 6) for row in rng.sample(groups[rating], 60)]
    redactor = PresidioRedactor()
    output: list[dict[str, str]] = []
    for rating in range(1, 6):
        group = sampled[(rating - 1) * 60:rating * 60]
        second_ids = {id(row) for row in rng.sample(group, 20)}
        for row in group:
            external_id = row.get("external_review_id") or row["review_text"]
            review_id = hashlib.sha256(external_id.encode("utf-8")).hexdigest()
            output.append({
                "review_id": review_id,
                "rating": row["rating"],
                "redacted_text": redactor.redact(row["review_text"]),
                "needs_second_label": "yes" if id(row) in second_ids else "no",
                "label_a": "", "label_b": "", "final_label": "",
            })
    if len({row["review_id"] for row in output}) != len(output):
        raise ValueError("sample contains duplicate external review IDs")
    rng.shuffle(output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(output)
    return len(output), sum(row["needs_second_label"] == "yes" for row in output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Local mapped upload CSV")
    parser.add_argument("--output", type=Path, default=Path("eval/labels/to_label.csv"))
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()
    count, second_count = make_sheet(args.source, args.output, seed=args.seed)
    print(f"Prepared {count} local rows; {second_count} need a second label: {args.output}")


if __name__ == "__main__":
    main()
