# ADR 004: Keep sentiment labeling local until privacy review

Status: Accepted for Phase 3 preparation (2026-10-20)

## Decision

Sample the 300-review holdout from the owner's locally mapped CSV, stratified
by star rating, and run the model-free redactor before writing the sheet.
Store `eval/labels/to_label.csv` only on the owner's laptop and ignore it in
Git. The redactor is not proven to remove every real person's details, so the
sheet needs a human privacy review before any remote upload or publication.
Star ratings select a balanced sample; human readers determine sentiment.
One hundred rows receive an independent second label and Cohen's kappa is
measured before the bake-off. The remaining 200 receive one label. The final
label is explicitly adjudicated when the two readers disagree.

The evaluation code refuses to publish a partial four-model comparison or an
LLM row without measured cost. LLM processing is through the tenant-scoped
`LLMClient` contract, which must enforce budgets and record usage. No real
review is sent to a model provider while that client and the owner's key are
unavailable. The worker's current VADER selection is a provisional offline
baseline, not the final model decision.

## Why

The Kaggle source contains real text, and the Phase 2 redactor is a pattern
baseline with known blind spots. Keeping the working sheet local prevents
accidental publication. Independent human labels make the holdout a genuine
test rather than a copy of the star ratings. A model choice based on unfilled
labels or invented LLM cost would contradict the project's measured promise.

## Alternatives considered

- Committing the redacted sheet now: rejected because residual private data
  may survive pattern redaction.
- Treating 1–2 stars as negative, 3 as neutral, and 4–5 as positive: rejected
  because the target would only measure agreement with a rating heuristic.
- Running only the lightweight baseline and declaring it the winner: rejected
  because the required comparison has four classifiers.

## Consequences

Phase 3's final bake-off and model-choice ADR remain blocked until the owner
labels the sheet and supplies an approved evaluation environment, model
artifact, and budgeted LLM client. Offline unit and integration tests remain
independent of downloads and third-party requests.
