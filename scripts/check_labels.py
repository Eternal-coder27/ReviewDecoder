"""Validate the private sheet and report label counts and agreement only."""

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages" / "ml"))

from reviewpulse_ml.eval.labels import agreement, load_labels


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sheet", type=Path)
    args = parser.parse_args()
    rows = load_labels(args.sheet)
    print(f"Validated {len(rows)} labeled reviews.")
    print(f"Final label counts: {dict(sorted(Counter(row.label for row in rows).items()))}")
    print(f"Independent-label agreement: {agreement(rows)}")


if __name__ == "__main__":
    main()
