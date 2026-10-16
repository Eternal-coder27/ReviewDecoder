# ADR 003: Model-free Presidio redaction for Phase 2

Date: 2026-10-16

Status: Accepted for synthetic Phase 2 verification

## Context

Review text can contain personal data. Phase 2 must redact it before downstream
processing and purge the raw copy on a retention schedule. The owner's laptop
must not download an ML model, and offline tests must work without a network.
Presidio's default NLP setup downloads a spaCy language model if none is found.

## Decision

- Use pinned Presidio Analyzer and Anonymizer libraries with `NoOpNlpEngine`.
  This runs built-in rule-based recognizers and our contextual name/location and
  Indian phone/ID recognizers without downloading a language model.
- The shared insert path creates `redacted_text` before the SQL insert. A
  redaction exception prevents that batch from being stored. The raw copy is
  retained only for the configured period and purged by a daily tenant-scoped
  Celery Beat job. Redis upload staging remains short-lived as in ADR 002.
- Generate fictional PII examples into ignored `eval/data/synthetic_pii.csv`.
  `make eval` measures exact entity spans and writes the committed
  `eval/results/redaction.json`. CI regenerates it and checks for drift.
- Continue to use only synthetic reviews in hosted smoke tests. The Kaggle
  dataset remains local and is not sent to the API or a model.

## Limits and follow-up

Pattern-only detection can miss arbitrary person names, locations, unusual
formats, and personal information outside the configured entities. The synthetic
result measures only the planted examples; it is not a real-world leakage rate.
Do not describe this configuration as universally privacy-safe or enable it
for a public real-review deployment. Before real data is ingested, evaluate a
broader representative redaction set and add a model-backed recognizer in an
environment that can host it, while keeping unit tests model-free. Review data
and detected values must never be logged or committed.

## Alternatives

- Download a spaCy NER model on the local laptop. Rejected under the owner's
  hardware constraint.
- Use regex alone. Presidio gives us tested structured-PII recognizers and a
  clear extension path, while the custom recognizers cover local formats.
