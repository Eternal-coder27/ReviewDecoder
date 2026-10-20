# TASKS.md: ReviewPulse build plan

Standing rules live in `AGENTS.md`. This file is the ordered work plan. Complete phases in order. Tick tasks as you finish them and add a line to the Status log at the bottom.

Legend: `[ ]` todo, `[x]` done, **HUMAN** = needs the owner (do everything else first, then ask).

---

## Phase 0: Foundations

- [x] Create the monorepo layout from `AGENTS.md` section 3 (empty packages with `__init__.py` / minimal Next.js app)
- [x] `docker-compose.yml`: Postgres with pgvector, Redis, api, worker, beat, web
- [x] FastAPI skeleton: `/health`, config via Pydantic Settings, structured logging
- [x] SQLAlchemy models + Alembic initial migration for the **full** schema in `AGENTS.md` section 5
- [x] Unique index on `reviews (tenant_id, source, external_review_id)`
- [x] Tooling: ruff, mypy, pytest, pre-commit, `Makefile` targets from `AGENTS.md` section 7
- [x] GitHub Actions: lint + test on every push; cache dependencies
- [x] `docs/adr/001-normalized-schema.md`

**Accept:** `make up` brings up a healthy stack; `make migrate` applies cleanly on an empty DB; `make lint test` passes locally and in CI.

---

## Phase 1: Ingestion

- [x] `NormalizedReview` + `ReviewSource` interfaces in `packages/ml`
- [x] `POST /api/v1/ingest/upload`: accept CSV and JSON; limits on file size and rows
- [x] Validation: `review_text` required; `rating` (1-5), `date`, `app_version`, `language` optional; reject bad rows with per-row reasons, keep good rows
- [x] `ingest_jobs` row per upload with status and counts (received, inserted, duplicates, rejected)
- [x] `ingest_review()`: single shared insert path, `ON CONFLICT DO NOTHING`, content-hash `external_review_id` for uploads
- [x] Celery task processes uploads in batches; endpoint returns a job ID immediately
- [x] `GET /api/v1/ingest/jobs/{id}` for status
- [x] `scripts/load_kaggle.py`: map the Kaggle Google Play reviews CSVs into the upload format
- [x] Tests: malformed rows, large files, re-upload creates zero duplicates, overlapping workers create zero duplicates

**Accept:** uploading a 12,000-row CSV inserts all valid rows; uploading it again inserts 0; bad rows are reported, not fatal.
**HUMAN:** download the Kaggle datasets into `eval/data/` (gitignored).

### Phase 1 dataset handoff (owner)

1. Download [Prakhar Rathi's Google Play Store Reviews dataset](https://www.kaggle.com/datasets/prakharrathi25/google-play-store-reviews) from Kaggle. It is a small CSV of app reviews; the published dataset contains review text, 1-5 star ratings, review IDs, timestamps, and app versions. These fields let us inspect the real-world column mapping and later exercise upload validation and duplicate detection. The Phase 1 acceptance test already uses synthetic data; downloading this file is not required for offline lint/tests or CI.
2. Extract the downloaded archive locally, if Kaggle supplies one. Put only the source CSV (commonly named `reviews.csv`) at `D:\Projects\ReviewDecoder\eval\data\reviews.csv`. Keep the original file and its header intact. `eval/data/` is ignored by Git; do not put raw reviews in `eval/labels/`, tests, docs, or a commit.
3. Check the CSV header without printing review text: `Get-Content eval/data/reviews.csv -TotalCount 1`. The expected source columns are `content` (required), `score`, `at`, `reviewCreatedVersion`, and `reviewId`. The mapper also accepts the alternative header names listed in `scripts/load_kaggle.py`. If the downloaded file has a different name or columns, use its actual path and ask for a mapper adjustment rather than editing the raw data by hand.
4. When you want an upload-format file, run `uv run --offline python scripts/load_kaggle.py eval/data/reviews.csv --output eval/data/upload_ready.csv` from the repository root. This writes `review_text,rating,date,app_version,language,external_review_id`; it omits source metadata such as `userName` and `userImage`. Both CSVs remain under `eval/data/`. The mapper reports rows transformed, not rows validated or inserted.
5. Confirm both files are ignored: `git check-ignore eval/data/reviews.csv eval/data/upload_ready.csv`. Check `git status --short` before any commit. Read the dataset's current license and terms on Kaggle before using it in a public demo or sharing any derived rows; if rights are unclear, keep it for private local inspection only and choose a clearly permitted dataset for publication.

**Data conditions:** use a UTF-8 CSV with one review per row and a nonempty recognized text column. For a later API upload, each review must be at most 10,000 characters, ratings (when present) must be integers from 1 to 5, dates must be ISO-style timestamps, and each upload must fit the 20,000-row and 20 MiB limits. The source CSV may include empty or invalid rows; the upload validator reports those separately. Review text may contain personal information even when the dataset is public. **Do not upload this real dataset to the API or a hosted service yet**: Phase 2's model-free redactor is verified only on a small fictional set and can miss arbitrary personal information (ADR 003). Kaggle star ratings are useful context, not a hand-labeled sentiment ground truth; the Phase 3 holdout is a separate owner-labeling task.

---

## Phase 2: PII redaction

- [x] `Redactor` implementation using Presidio (emails, phone numbers, person names, locations, credit cards, URLs, IP addresses) with custom recognizers for locale-specific phone/ID formats
- [x] Redaction runs as the first processing step after ingest; `redacted_text` filled before any other stage runs
- [x] Scheduled purge job: null out `raw_text` after `RAW_TEXT_RETENTION_DAYS` (default 30)
- [x] `eval/data/synthetic_pii.csv` generator script: reviews with planted fake emails, names, phones and the expected entities
- [x] `make eval` computes redaction precision and recall on the synthetic set, writes `eval/results/redaction.json`
- [x] Tests: leakage test (no planted entity survives in `redacted_text`), purge job test

**Accept:** leakage test passes; redaction metrics file exists; purge job verified.

---

## Phase 3: Sentiment and model bake-off

- [x] `SentimentClassifier` implementations: `VaderClassifier`, `HFPretrainedClassifier`, `FinetunedClassifier` (loads from a path or Hub ID), `LLMClassifier` (strict JSON via `LLMClient`)
- [x] Confidence threshold config; low-confidence predictions set `is_uncertain=True` (label still returned)
- [x] `scripts/make_labeling_sheet.py`: sample 300 reviews (stratified by rating) into `eval/labels/to_label.csv`; 100 rows flagged for double-labeling
- [x] `eval/labels/` loader and agreement script (Cohen's kappa for the double-labeled rows)
- [x] `reviewpulse_ml/eval/bakeoff.py`: run every classifier on the labeled holdout; record accuracy, macro-F1, per-class precision/recall/F1, confusion matrix, latency per review, and cost per 1,000 reviews (LLM)
- [ ] Output `eval/results/bakeoff.json` and a rendered `eval/results/bakeoff.md` table
- [x] `notebooks/finetune_distilbert.ipynb` (or script) with instructions for free Colab/Kaggle GPU; weights not committed
- [x] Pipeline task: classify new reviews with the configured production model; store `model_version`
- [ ] `docs/adr/00X-sentiment-model-choice.md` explaining the choice from real results

**Accept:** bake-off files generated from the real labeled set; production classifier selectable by config; neutral-class performance discussed honestly in the ADR.
**HUMAN:** hand-label `to_label.csv`; run fine-tuning in Colab; provide an LLM API key.

**Current Phase 3 gate:** the private 300-row sheet has been generated locally and is Git-ignored. The four-model bake-off files and final model-choice ADR are pending actual human labels, approved model artifacts, a budgeted LLM provider client/key, and measured costs. VADER is a provisional offline worker baseline; do not present it as the selected winner. See `docs/PHASE_3_LABELING_GUIDE.md`.

---

## Phase 4: Themes

- [ ] Embedding step (sentence-transformers) writing to `embeddings` (pgvector); batch processing; skip already-embedded reviews
- [ ] BERTopic wrapper: UMAP + HDBSCAN, configurable `min_cluster_size`, outlier handling; per-tenant models versioned and stored as artifacts (path in config)
- [ ] Write `themes` and `review_themes` (with `relevance_score`) for each fit
- [ ] Incremental assignment of new reviews to existing themes by nearest centroid; scheduled full re-cluster
- [ ] LLM naming step: input is cluster keywords + up to N redacted sample reviews (with IDs); output JSON `{name, summary, supporting_review_ids}` validated by Pydantic
- [ ] **Citation verification:** reject and log any `supporting_review_ids` not in the cluster; fall back to keyword label when invalid after retries
- [ ] Theme endpoints: `GET /api/v1/themes` (ranked by review count), `GET /api/v1/themes/{id}/reviews` (paginated redacted verbatims)
- [ ] Evaluation script: topic coherence, plus `eval/labels/theme_ratings.csv` template for human 1-5 interpretability ratings of 50 themes
- [ ] Tests: invalid citation rejected and logged; theme reviews endpoint returns only the tenant's redacted text

**Accept:** a fitted tenant has ranked themes; every theme returns real linked verbatims; citation test passes.
**HUMAN:** rate 50 themes for interpretability.

---

## Phase 5: Evaluation harness and CI gate

- [ ] `make eval` writes `validation_runs` rows and `eval/results/*.json`
- [ ] `eval/golden/`: fixed sample and expected pipeline output; golden-file regression test
- [ ] CI step: fail if production model macro-F1 on the committed holdout drops below `EVAL_MIN_MACRO_F1` (config, set from the first real result minus a small margin)
- [ ] `GET /api/v1/validation/latest` returns the metrics and confusion matrix for the dashboard tile

**Accept:** deliberately degrading the model on a branch makes CI fail.

---

## Phase 6: Live sync

- [ ] `GooglePlaySource` implementing `ReviewSource` using the official Play Developer API `reviews.list` with service-account auth; handle pagination and quotas with backoff and jitter
- [ ] Record real or sanitized API responses into `apps/api/tests/fixtures/google_play/`; mocked integration tests replay them
- [ ] **Mock store server** (`scripts/mock_store_server.py`) that serves the recorded fixtures with the same shapes, so the full sync flow can be demoed without a live app
- [ ] Credential storage with envelope encryption; API never returns credentials; connection moves to `needs_reconnect` on auth failure
- [ ] Celery Beat: per-tenant scheduled polling task; deduplicates through the unique index; writes `ingest_jobs`
- [ ] Endpoints: connect store, disconnect, trigger sync, sync status
- [ ] (Stretch) `AppStoreSource` using App Store Connect API: ES256 JWT regenerated before 20-minute expiry, pagination per territory

**Accept:** with the mock server, a new fixture review appears in the DB after a scheduled run with no manual action; revoked credentials show `needs_reconnect`.
**HUMAN:** Play Console service account and a test app; Apple key for the stretch goal.

---

## Phase 7: Drift detection and alerts

- [ ] Bucket reviews by week and by `app_version`
- [ ] Population Stability Index and chi-square on sentiment distribution; Jensen-Shannon divergence on theme share; minimum sample size guard
- [ ] `drift_alerts` with states `open`, `acknowledged`, `resolved`; endpoints to list and acknowledge
- [ ] Delivery: email (SMTP) and Slack webhook, configurable per tenant
- [ ] `eval/drift_experiment.py`: run N unchanged window pairs (false-alarm rate) and injected shifts of known size (detection rate); write `eval/results/drift.json`
- [ ] Tests: unchanged windows stay quiet; injected shift fires; tiny windows never alert

**Accept:** drift metrics file exists with both rates; an alert is delivered to a test inbox or webhook.

---

## Phase 8: Frontend

- [ ] Next.js App Router + TypeScript strict + Tailwind; client generated from the OpenAPI schema (`make client`)
- [ ] Pages: Overview (sentiment breakdown, top themes), Themes, Theme detail (verbatims with pagination), Validation (accuracy, macro-F1, confusion matrix), Drift (trend chart, alerts), Sources and sync status, Upload (with job progress), Reports, Settings
- [ ] Loading, empty and error states everywhere; responsive layout; keyboard accessible
- [ ] Component tests for key views; Playwright e2e for: upload then see results, click a theme then see verbatims

**Accept:** an outsider can find the top complaint and show its evidence within two minutes (owner to verify).

---

## Phase 9: Multi-tenancy and security

- [ ] **Ask the owner** which auth provider to use, then integrate it
- [ ] `tenant_id` from session via a single dependency; roles `admin`, `analyst`, `viewer` enforced per endpoint
- [ ] Postgres row-level security policies on every tenant table; tests proving they work even if application filters are missing
- [ ] Rate limiting per tenant and per IP on upload, sync, and auth-adjacent endpoints
- [ ] `audit_log` entries for credential changes, exports, API key creation, role changes
- [ ] Tenant isolation matrix test (every endpoint, tenant A vs tenant B)
- [ ] Dependabot + `pip-audit` + `npm audit` in CI

**Accept:** isolation matrix passes on every route; RLS test passes.

---

## Phase 10: Reports, public API, cost control

- [ ] CSV and PDF report export (redacted text only)
- [ ] Per-tenant API keys (hashed at rest), scopes, rotation; documented public endpoints for themes, sentiment, validation, drift
- [ ] Outbound webhooks (drift alerts, sync failures) with HMAC signatures
- [ ] LLM cost tracking in `llm_usage`; per-tenant monthly budget cap that blocks further calls; dashboard view of spend
- [ ] Cache LLM results by input hash so unchanged reviews are never re-sent

**Accept:** public API works with a key via curl; exceeding a test budget visibly blocks LLM calls.

---

## Phase 11: Deployment and observability

- [ ] Multi-stage Dockerfiles for api/worker/beat and web; non-root users; healthchecks
- [ ] Staging and production environment configs (`infra/`), secrets via platform env vars
- [ ] Deploy pipeline: run migrations, then deploy; rollback notes in `docs/`
- [ ] Sentry in api, worker and web; structured logs; uptime check; documented backup and tested restore
- [ ] `make load`: Locust or k6 script uploading 10,000 reviews; writes throughput and p95 to `eval/load/results.json`
- [ ] Model artifacts stored in object storage or Hugging Face Hub; worker memory limits documented

**Accept:** public staging and production URLs; a forced error appears in Sentry; load results committed.
**HUMAN:** create hosting accounts and provide env vars; approve production deploy.

---

## Phase 12: Documentation and storytelling

- [ ] README: what it is, demo GIF placeholder, architecture diagram (Mermaid), quickstart in one command, results tables generated from `eval/results/`
- [ ] 5-8 ADRs covering the main decisions
- [ ] `docs/architecture.md`, API docs link, security and privacy notes (what is stored, retention, redaction)
- [ ] Seeded demo tenant using only sample data with no real PII (`make seed`)
- [ ] `docs/RESUME_NOTES.md`: list every measurable claim with the file that proves it; unfinished items marked as designed

**Accept:** a stranger can clone, run, and evaluate the project from the README alone.
**HUMAN:** record the 2-3 minute demo video; write the short write-up.

---

## First prompt to paste into Codex

> Read AGENTS.md and TASKS.md in full. Start Phase 0. Create the monorepo layout, docker-compose, FastAPI skeleton, the full SQLAlchemy schema with an Alembic initial migration, the Makefile targets, pre-commit/ruff/mypy/pytest setup, and the GitHub Actions workflow. Make `make lint` and `make test` pass offline. When done, tick the Phase 0 tasks, add a Status log entry, and summarize what you did and what you need from me before Phase 1.

## Prompt for each later phase

> Continue with the next unchecked phase in TASKS.md. Restate the acceptance criteria, implement with tests, run `make lint` and `make test`, tick the tasks, update the Status log, and list anything you need from me (marked HUMAN) before moving on.

---

## Status log

| Date | Phase | What changed | Next |
|---|---|---|---|
| 2026-10-12 | 0 | All eight foundations tasks committed and pushed; offline Ruff, mypy, pytest, ESLint and TypeScript checks pass. Alembic SQL renders; live Docker migration awaits CI or a Docker host. | Review CI and Compose health, then begin Phase 1 only when requested; owner supplies Kaggle data for ingestion validation. |
| 2026-10-13 | 0 verification | Added a hosted Compose smoke job for all six services, live migrations, pgvector, RLS, review index, and HTTP health. Runtime containers use locked offline Python dependencies. | Confirm both CI jobs pass before declaring the Phase 0 acceptance gate met. |
| 2026-10-13 | 0 accepted | GitHub Actions run [38439407642](https://github.com/Eternal-coder27/ReviewDecoder/actions/runs/38439407642) passed both lint-test-migrate and compose-smoke, including the healthy six-service stack and fresh database migration. | Phase 1 remains untouched; owner supplies Kaggle data when ready to begin ingestion. |
| 2026-10-13 | 0 study guide | Added `docs/PHASE_0_STUDY_GUIDE.md` covering architecture, file map, runtime paths, database constraints, verification, errors and fixes, and interview questions. Local Ruff, mypy, pytest, ESLint, and TypeScript checks passed. | Owner studies Phase 0; begin Phase 1 only when requested. |
| 2026-10-14 | 1 contracts | Added the exact shared review and processing interfaces, deterministic offline fakes, and contract tests; lint, type checks, and tests passed. | Implement the tenant-scoped upload path and validation without exposing unauthenticated tenant selection. |
| 2026-10-14 | 1 accepted (synthetic) | Bounded CSV/JSON ingestion, safe row errors, tenant-scoped development session, Redis staging, Celery batches, conflict-safe inserts, job status, and Kaggle mapper are implemented. Local Ruff, mypy, pytest (30 passed), ESLint and TypeScript passed. GitHub Actions run [38528120762](https://github.com/Eternal-coder27/ReviewDecoder/actions/runs/38528120762) passed both jobs, including a synthetic 12,000-row insert, zero-insert re-upload, bad-row report, and overlapping jobs against PostgreSQL. | Owner downloads Kaggle CSVs into ignored `eval/data/` for real column-mapping review; do not ingest personal review data until Phase 2 redaction and retention are verified. |
| 2026-10-15 | 1 dataset handoff | Documented a specific lightweight Kaggle review CSV, local placement and mapping commands, input limits, Git ignore check, and the Phase 2 privacy boundary. | Owner places the CSV in `eval/data/` for local inspection; real ingestion waits for verified redaction and retention. |
| 2026-10-17 | 2 accepted (synthetic) | Presidio pattern redaction runs before review insert; a daily tenant-scoped job purges expired raw text. Offline Ruff, mypy, pytest (38 passed), ESLint, and TypeScript checks passed; synthetic metrics regenerated without diff. Owner's GitHub Actions screenshot shows a green run for commit `be7b3bf`, whose CI includes the PostgreSQL purge smoke check. | Stop before Phase 3. Keep real Kaggle reviews local: the model-free detector needs broader evaluation before real-review ingestion. |
| 2026-10-17 | 1 study guide | Added `docs/PHASE_1_STUDY_GUIDE.md` with the Phase 0 connection, full ingestion path, file map, dataset mapping, synthetic smoke evidence, observed obstacles, limitations, and interview practice. | Owner studies Phase 1; Phase 3 remains untouched until requested. |
| 2026-10-20 | 2 study guide | Added `docs/PHASE_2_STUDY_GUIDE.md` with a beginner-friendly Phase 0/1/2 walkthrough, redactor and purge internals, fictional evaluation math, verification limits, observed obstacles, and interview practice. | Owner studies Phase 2; keep real reviews local and leave Phase 3 untouched until requested. |
| 2026-10-20 | 3 implementation | Added four classifier adapters, configurable uncertainty, private stratified labeling sheet and Cohen-kappa validator, full bake-off harness, remote fine-tuning script, and redacted-only tenant classification worker. Offline Ruff, mypy, pytest (46 passed), ESLint, and TypeScript passed. Added hosted PostgreSQL smoke check; its CI result remains pending. No real bake-off metrics were generated. | Owner labels the ignored 300-row sheet (100 second labels); arrange approved remote fine-tuning and budgeted LLM provider. Then run the real bake-off, commit results, and write the model-choice ADR before Phase 4. |
| 2026-10-20 | 3 labeling assistance | Reviewed all 300 locally redacted reviews and added separate `ai_suggestion` and `ai_review_priority` columns to the ignored sheet. The original sheet is backed up locally; review IDs, text, flags, and human-label cells are unchanged. These AI suggestions are not human ground truth and cannot unlock the real bake-off. | Owner reviews all 300 suggestions against the text and obtains independent second labels for the 100 flagged rows; then adjudicates final labels. |
