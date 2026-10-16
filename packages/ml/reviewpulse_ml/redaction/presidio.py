"""Model-free Presidio redaction for the English Phase 2 pipeline.

The no-op NLP engine prevents implicit spaCy model downloads. Built-in pattern
recognizers cover structured PII; narrow custom patterns cover contextual names,
locations, and Indian phone/ID formats. Unknown names and locations can be missed.
"""

from presidio_analyzer import (
    AnalyzerEngine,
    Pattern,
    PatternRecognizer,
    RecognizerRegistry,
    RecognizerResult,
)
from presidio_analyzer.nlp_engine import NoOpNlpEngine
from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import OperatorConfig
from presidio_anonymizer.entities import RecognizerResult as AnonymizerResult

ENTITY_TYPES = [
    "EMAIL_ADDRESS", "PHONE_NUMBER", "PERSON", "LOCATION", "CREDIT_CARD",
    "URL", "IP_ADDRESS", "IN_AADHAAR", "IN_PAN",
]


def _custom_recognizers() -> list[PatternRecognizer]:
    return [
        PatternRecognizer(
            supported_entity="PERSON",
            name="Contextual person name",
            patterns=[Pattern(
                "stated name", r"(?<=\bname is )[A-Z][a-z]+(?: [A-Z][a-z]+){1,2}", 0.7,
            )],
        ),
        PatternRecognizer(
            supported_entity="LOCATION",
            name="Contextual location",
            patterns=[Pattern(
                "residence", r"(?<=\blive in )[A-Z][a-z]+(?: [A-Z][a-z]+){0,2}", 0.65,
            )],
        ),
        PatternRecognizer(
            supported_entity="PHONE_NUMBER",
            name="Indian mobile number",
            patterns=[Pattern(
                "Indian mobile", r"(?<!\w)(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\w)", 0.8,
            )],
        ),
        PatternRecognizer(
            supported_entity="IN_AADHAAR",
            name="Indian Aadhaar format",
            patterns=[Pattern("Aadhaar format", r"(?<!\d)\d{4}[ -]\d{4}[ -]\d{4}(?!\d)", 0.7)],
        ),
        PatternRecognizer(
            supported_entity="IN_PAN",
            name="Indian PAN format",
            patterns=[Pattern("PAN format", r"(?<!\w)[A-Z]{5}\d{4}[A-Z](?!\w)", 0.7)],
        ),
    ]


class PresidioRedactor:
    """Redact supported English PII locally without loading a language model."""

    def __init__(self) -> None:
        nlp = NoOpNlpEngine(models=[{"lang_code": "en", "model_name": ""}])
        registry = RecognizerRegistry(supported_languages=["en"])
        registry.load_predefined_recognizers(nlp_engine=nlp, languages=["en"])
        for recognizer in _custom_recognizers():
            registry.add_recognizer(recognizer)
        self.analyzer = AnalyzerEngine(
            registry=registry, nlp_engine=nlp, supported_languages=["en"],
        )
        self.anonymizer = AnonymizerEngine()

    def _results(self, text: str) -> list[RecognizerResult]:
        """Prefer complete PII spans to overlapping fragments."""
        results = self.analyzer.analyze(text=text, language="en", entities=ENTITY_TYPES)
        candidates: list[RecognizerResult] = []
        for result in results:
            end = result.end
            if result.entity_type == "URL":
                while end > result.start and text[end - 1] in ".,!?;":
                    end -= 1
            if end > result.start:
                candidates.append(RecognizerResult(
                    result.entity_type, result.start, end, result.score,
                ))
        chosen: list[RecognizerResult] = []
        for result in sorted(candidates, key=lambda item: (item.end - item.start, item.score),
                             reverse=True):
            if not any(result.start < kept.end and kept.start < result.end for kept in chosen):
                chosen.append(result)
        return sorted(chosen, key=lambda item: item.start)

    def detect(self, text: str) -> list[tuple[str, int, int]]:
        """Return entity type and character span for evaluation, never the value."""
        return [(result.entity_type, result.start, result.end) for result in self._results(text)]

    def redact(self, text: str) -> str:
        results = [
            AnonymizerResult(item.entity_type, item.start, item.end, item.score)
            for item in self._results(text)
        ]
        return self.anonymizer.anonymize(
            text=text,
            analyzer_results=results,
            operators={"DEFAULT": OperatorConfig("replace", {"new_value": "[REDACTED]"})},
        ).text
