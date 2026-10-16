"""Generate deterministic, entirely fictional PII examples under ignored eval/data/."""

import argparse
import csv
import json
from pathlib import Path

CASES: list[tuple[str, list[tuple[str, str]]]] = [
    ("My name is Mira Sharma. The app freezes.", [("PERSON", "Mira Sharma")]),
    ("I live in Jaipur. Search fails after updating.", [("LOCATION", "Jaipur")]),
    ("Email mira.sharma@example.com about the crash.",
     [("EMAIL_ADDRESS", "mira.sharma@example.com")]),
    ("Call me at +91 98765 43210 when this is fixed.",
     [("PHONE_NUMBER", "+91 98765 43210")]),
    ("My Aadhaar 1234 5678 9012 should not appear here.",
     [("IN_AADHAAR", "1234 5678 9012")]),
    ("The PAN ABCDE1234F is shown on screen.", [("IN_PAN", "ABCDE1234F")]),
    ("Card 4111 1111 1111 1111 was displayed by mistake.",
     [("CREDIT_CARD", "4111 1111 1111 1111")]),
    ("The help link is https://example.org/help.", [("URL", "https://example.org/help")]),
    ("The app exposes 192.0.2.7 in diagnostics.", [("IP_ADDRESS", "192.0.2.7")]),
    ("The latest update freezes on launch.", []),
    ("Please add a dark mode toggle.", []),
]


def generate(path: Path) -> int:
    """Write expected entity types and exact spans, without any real review input."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["review_text", "expected_entities"])
        writer.writeheader()
        for text, entities in CASES:
            expected = [
                {"type": entity_type, "start": text.index(value),
                 "end": text.index(value) + len(value)}
                for entity_type, value in entities
            ]
            writer.writerow({"review_text": text, "expected_entities": json.dumps(expected)})
    return len(CASES)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("eval/data/synthetic_pii.csv"))
    args = parser.parse_args()
    print(f"Generated {generate(args.output)} fictional reviews at {args.output}")


if __name__ == "__main__":
    main()
