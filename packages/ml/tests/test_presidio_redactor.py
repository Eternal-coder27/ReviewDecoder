"""Offline leakage checks for model-free Presidio redaction."""

import pytest
from scripts.generate_synthetic_pii import CASES

from reviewpulse_ml.redaction.presidio import PresidioRedactor


@pytest.mark.unit
def test_planted_pii_is_removed() -> None:
    redactor = PresidioRedactor()
    text = (
        "My name is Mira Sharma. I live in Jaipur. Email mira.sharma@example.com, "
        "phone +91 98765 43210, Aadhaar 1234 5678 9012, PAN ABCDE1234F. "
        "Card 4111 1111 1111 1111; visit https://example.org/help or 192.0.2.7."
    )
    output = redactor.redact(text)
    for value in (
        "Mira Sharma", "Jaipur", "mira.sharma@example.com", "+91 98765 43210",
        "1234 5678 9012", "ABCDE1234F", "4111 1111 1111 1111",
        "https://example.org/help", "192.0.2.7",
    ):
        assert value not in output
    assert "[REDACTED]" in output


@pytest.mark.unit
def test_safe_review_text_survives() -> None:
    assert PresidioRedactor().redact("The latest update freezes on launch.") == (
        "The latest update freezes on launch."
    )


@pytest.mark.unit
def test_all_planted_synthetic_values_are_removed() -> None:
    redactor = PresidioRedactor()
    for text, entities in CASES:
        output = redactor.redact(text)
        for _entity_type, value in entities:
            assert value not in output
