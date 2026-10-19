# Phase 2 study guide: hiding personal information

This guide explains Phase 2 in small steps. You can start with the story and
picture, then return to the code sections when the basic idea feels familiar.
It builds on the [Phase 0 guide](PHASE_0_STUDY_GUIDE.md) and
[Phase 1 guide](PHASE_1_STUDY_GUIDE.md). The implementation decision is in
[ADR 003](adr/003-model-free-redaction.md).

**The short answer:** Phase 0 built the rooms and storage. Phase 1 built the
path that carries reviews into storage. Phase 2 put a redacting step on that
path and added a scheduled cleanup for old raw text. It also created fictional
examples to measure and test those steps. Phase 3 sentiment work has not
started.

## 1. A story before the technical words

Imagine a review says:

> My name is Mira Sharma. Email mira.sharma@example.com. The app freezes.

The useful product fact is **"The app freezes."** The name and email address
are personal details. A **redactor** is like a careful black marker: it finds
details it recognizes and replaces them with `[REDACTED]`. The system then has
two different pieces of text:

| Name in the database | What it means | How long it is kept |
|---|---|---|
| `raw_text` | The original review, which might contain personal information. | Temporarily, until the retention purge runs. |
| `redacted_text` | The review after recognized personal details are replaced. | The copy later analysis is designed to use. |

For this fictional example, the protected copy should keep the complaint and
hide the planted name and email. A redactor can miss things, so **"should"
does not mean "guaranteed for every real review."** That difference is the
most important lesson of Phase 2.

## 2. A few words you will see in the code

| Word | Plain meaning here |
|---|---|
| PII | Personally identifiable information, such as a name, email, phone number, or ID number. |
| Entity | A detected kind of PII, for example `EMAIL_ADDRESS` or `PERSON`. |
| Recognizer | A detector that looks for one or more entity patterns. |
| Span | The start and end character positions of a detected piece of text. A span points to a value without storing that value in the evaluation result. |
| Presidio | The library used to analyze text and replace recognized spans. Its analyzer finds candidates; its anonymizer performs the replacement. |
| Pattern | A rule for a recognizable format, such as an email address or a phone-number shape. |
| NLP model | A language model that can use sentence context. Phase 2 deliberately does not load one on the laptop. |
| Retention | The rule for how long the raw database copy may remain. |
| Purge | An update that sets old `raw_text` values to `NULL`; it keeps `redacted_text` and the rest of the review row. |
| Synthetic data | Completely fictional test examples whose expected private pieces we already know. |

## 3. How the three phases fit together

| Phase | Its job | What Phase 2 receives from it |
|---|---|---|
| **0: Foundations** | Creates PostgreSQL tables, migrations, the `reviews.raw_text` and `reviews.redacted_text` columns, Redis, API, worker, Beat, Docker Compose, and CI. | Places to store both versions of a review and a running worker/scheduler design. No new database migration was needed for Phase 2. |
| **1: Ingestion** | Accepts CSV/JSON, validates rows, makes `NormalizedReview` objects, stages an upload in Redis, queues a worker, and inserts through one shared function. | One central insertion point where every normalized source can be redacted before storage. |
| **2: Redaction and retention** | Detects supported PII, fills `redacted_text` before insert, tests that planted values disappear, measures a fictional set, and schedules a raw-text purge. | A privacy boundary for later sentiment, themes, displays, and exports to build upon. Those later features are not implemented yet. |

```mermaid
flowchart LR
    A[Phase 1 upload API] -->|short-lived raw bytes| B[(Redis staging)]
    B -->|job ID wakes worker| C[Celery ingestion worker]
    C --> D[NormalizedReview]
    D --> E[Phase 2 Presidio redactor]
    E -->|raw and redacted columns| F[(Phase 0 reviews table)]
    G[Phase 0 Celery Beat] -->|daily task message| H[Phase 2 purge worker]
    H -->|old raw_text becomes NULL| F
    F -->|redacted_text is intended input| I[Later analysis phases]
```

The picture shows **two clocks**. The upload path happens when someone submits
a review. The cleanup path runs later on a schedule. The diagram does not mean
Redis holds only redacted text: Phase 1 temporarily stages the **original
upload bytes** there for up to one hour. Celery task arguments contain IDs,
not the review text.

## 4. Follow one review through the actual code

1. The Phase 1 API validates the upload in
   [`upload_parser.py`](../apps/api/reviewpulse_api/services/upload_parser.py).
   A good row becomes a `NormalizedReview` with `raw_text`. The job and staging
   flow are explained in the [Phase 1 guide](PHASE_1_STUDY_GUIDE.md).
2. [`workers/ingest.py`](../apps/api/reviewpulse_api/workers/ingest.py) loads
   the staged upload and calls `ingest_reviews()` with the session tenant ID.
3. [`services/ingestion.py`](../apps/api/reviewpulse_api/services/ingestion.py)
   gets a `PresidioRedactor`. The `@lru_cache` means a worker process can reuse
   its redactor instead of rebuilding its recognizers for every review.
4. For each review, `_insert_batch()` creates SQL values. It calls
   `redactor.redact(review.raw_text)` to fill `redacted_text` **before** it
   sends an `INSERT` to PostgreSQL. The SQL values also contain the original
   `raw_text` because the retention rule keeps it temporarily.
5. If redaction raises an exception, the batch's `INSERT` is not executed.
   The worker's error handling retries and eventually marks the job failed
   with a generic reason. The test checks that a broken redactor does not
   silently store an unredacted review.
6. PostgreSQL uses the Phase 0 unique review index with Phase 1's
   `ON CONFLICT DO NOTHING`. A duplicate review is still a duplicate. The
   privacy change did not create a second ingestion path or bypass idempotency.
7. Later, the purge task checks each tenant's old review rows and sets only
   `raw_text` to `NULL`. The redacted text, review ID, rating, and other
   metadata remain.

This is the meaning of **"redact before downstream processing."** The
redactor runs before a review is written for later stages to use. It does not
erase the original bytes while they are arriving over HTTP or briefly waiting
in Redis, and it does not mean the database never holds `raw_text`.

## 5. How the redactor finds and replaces text

[`presidio.py`](../packages/ml/reviewpulse_ml/redaction/presidio.py) implements
the `Redactor` interface introduced in Phase 1:

```python
class Redactor(Protocol):
    def redact(self, text: str) -> str: ...
```

The interface says what the ingestion service needs: give it text and receive
protected text. The service does not need to know the details of every
recognizer. Tests can pass a `FakeRedactor` or a deliberately broken one.

The implementation builds a Presidio analyzer and anonymizer:

1. The analyzer loads built-in English **pattern** recognizers. We also add
   custom patterns for contextual names (`name is ...`), contextual locations
   (`live in ...`), Indian mobile-number shapes, Aadhaar shapes, and PAN shapes.
2. The analyzer is asked for email, phone, person, location, credit card, URL,
   IP address, Aadhaar, and PAN entities. It returns candidates with entity
   type, character start/end, and a score.
3. `_results()` trims trailing punctuation from a URL match, then resolves
   overlapping candidates by preferring a longer span and, for equal lengths,
   a higher score. This avoids replacing fragments twice. It does **not**
   prove that the chosen candidate is always the correct one.
4. `detect()` returns only `(entity type, start, end)` tuples. The evaluator
   compares these to expected positions; it does not write detected values to
   the metrics file.
5. `redact()` passes the chosen spans to Presidio Anonymizer, which replaces
   them with `[REDACTED]`.

### Why there is no local language-model download

The owner's laptop must stay light and offline for verification. Presidio can
use an NLP engine, but this implementation supplies `NoOpNlpEngine`, which
does not load a spaCy language model. Presidio's pattern recognizers still
run. The trade-off is serious: an unknown name or place in ordinary prose may
not match our narrow contextual rules. For example, the code's `PERSON`
pattern expects `name is` followed by capitalized words; it is not a general
person-name detector. [ADR 003](adr/003-model-free-redaction.md) records this
choice and the need for broader evaluation before real-data use.

The two Presidio libraries are pinned in [`pyproject.toml`](../pyproject.toml)
and their resolved dependencies are captured in [`uv.lock`](../uv.lock).
Installing libraries once is different from downloading an ML model. The
offline lint, test, and synthetic-evaluation commands do not fetch a model.

## 6. The purge is a separate job

[`core/config.py`](../apps/api/reviewpulse_api/core/config.py) defines
`RAW_TEXT_RETENTION_DAYS` through Pydantic Settings, with a default of 30 and
a minimum of one. [`workers/celery_app.py`](../apps/api/reviewpulse_api/workers/celery_app.py)
registers a daily Beat entry for `reviewpulse.purge_raw_reviews`.
[`workers/purge.py`](../apps/api/reviewpulse_api/workers/purge.py) implements
the work:

1. `purge_all_tenants()` lists tenant IDs, then opens a separate transaction
   for each tenant. It sets that transaction's tenant context.
2. `purge_tenant_raw_text()` converts the current time to UTC and computes
   `cutoff = now - retention_days`.
3. The SQL `UPDATE` selects rows for **that tenant** where `raw_text IS NOT
   NULL` and `created_at < cutoff`, then writes `raw_text = NULL`. It uses the
   row's **ingestion `created_at`**, not the app-store `review_date`.
4. Repeating the task does not clear extra columns: already-purged rows have
   `raw_text IS NULL` and no longer match. The Celery task retries failures
   with backoff and does not log review text.

**A timing example:** if a review row was created 31 days before the task's
`now` and retention is 30 days, it matches. A row created 29 days before does
not. Because Beat runs daily, "30 days" is an eligibility threshold, not a
promise that the text disappears at the exact second it turns 30 days old.
Both Beat and a worker must be running for the scheduled task to execute.

The hosted smoke test calls `purge_tenant_raw_text()` directly against
PostgreSQL. A unit test checks the daily Beat configuration. Together they
verify the SQL behavior and schedule registration, but they do **not** record
a real passage of a day or prove Beat fired automatically in production.

## 7. How we measured it with fictional examples

We must not make a quality claim from memory. Phase 2 includes a generator,
an evaluator, and a committed result:

| File | Job |
|---|---|
| [`scripts/generate_synthetic_pii.py`](../scripts/generate_synthetic_pii.py) | Writes fictional review sentences and expected entity types and exact character positions. |
| `eval/data/synthetic_pii.csv` | Generated input on your machine or CI. It is Git ignored. It contains fictional text, yet remains a generated data file rather than a source artifact. |
| [`scripts/eval_redaction.py`](../scripts/eval_redaction.py) | Runs `detect()` on each sentence and compares type/start/end triples with the expected ones. |
| [`eval/results/redaction.json`](../eval/results/redaction.json) | Committed measurements generated by that script. CI regenerates it and checks that it has not changed. |

The generated set has 11 short, hand-written fictional reviews: nine planted
PII examples and two without expected PII. The
[committed result](../eval/results/redaction.json) reports **9 true positives,
0 false positives, and 0 false negatives** for those exact spans. Its
precision and recall are both 1.0 **on this tiny designed set only**.

Think of it like an answer key:

- **True positive:** the detector marked the same kind of PII at exactly the
  expected character positions.
- **False positive:** it marked a span that is absent from the answer key.
- **False negative:** it missed an expected span.
- **Precision:** of all marked spans, the fraction that matched the key.
- **Recall:** of all spans on the key, the fraction that were found.

Here, precision is `9 / (9 + 0)` and recall is `9 / (9 + 0)`. These numbers
are narrow by design: the examples use supported formats, and the evaluator
checks exact spans and types. They are **not** a measured real-world leakage
rate, and they do not tell us how often arbitrary names or addresses in the
Kaggle dataset would be missed. A large or representative evaluation has not
been performed.

There is also a different **leakage test** in
[`test_presidio_redactor.py`](../packages/ml/tests/test_presidio_redactor.py):
it plants fictional values, calls `redact()`, and checks those values are
absent from the output. That test asks "did the protected sentence still
contain the planted secret?" The evaluator asks "how exactly did the
detector's spans compare with the answer key?" Both are useful, but neither
guarantees safety for every real review.

## 8. Which files Phase 2 added or changed

| File | Why it is here |
|---|---|
| [`packages/ml/reviewpulse_ml/redaction/presidio.py`](../packages/ml/reviewpulse_ml/redaction/presidio.py) | The model-free Presidio detector and replacement implementation. |
| [`apps/api/reviewpulse_api/services/ingestion.py`](../apps/api/reviewpulse_api/services/ingestion.py) | Calls the redactor before the existing Phase 1 conflict-safe insert. |
| [`apps/api/reviewpulse_api/workers/purge.py`](../apps/api/reviewpulse_api/workers/purge.py) | Selects eligible raw-text rows per tenant and performs the scheduled cleanup. |
| [`apps/api/reviewpulse_api/workers/celery_app.py`](../apps/api/reviewpulse_api/workers/celery_app.py) | Registers purge tasks and the daily Beat schedule alongside ingestion tasks. |
| [`apps/api/reviewpulse_api/core/config.py`](../apps/api/reviewpulse_api/core/config.py) | Adds configurable `raw_text_retention_days`. |
| [`scripts/generate_synthetic_pii.py`](../scripts/generate_synthetic_pii.py) | Generates the ignored fictional CSV with expected entities and spans. |
| [`scripts/eval_redaction.py`](../scripts/eval_redaction.py) | Calculates exact-span counts, precision, and recall. |
| [`eval/results/redaction.json`](../eval/results/redaction.json) | Stores the measured fictional-set result in Git. |
| [`scripts/phase2_smoke.py`](../scripts/phase2_smoke.py) | Checks real PostgreSQL insertion, protected text, retention cutoff, tenant scope, and repeat purge using fictional reviews. |
| [`packages/ml/tests/test_presidio_redactor.py`](../packages/ml/tests/test_presidio_redactor.py) | Checks that planted values disappear and a harmless sentence remains unchanged. |
| [`packages/ml/tests/test_redaction_eval.py`](../packages/ml/tests/test_redaction_eval.py) | Checks that the fictional generator/evaluator works offline. |
| [`apps/api/tests/test_ingestion.py`](../apps/api/tests/test_ingestion.py) | Extends the shared-insert tests to check redacted values and fail-closed behavior. |
| [`apps/api/tests/test_purge.py`](../apps/api/tests/test_purge.py) | Checks SQL filters, UTC cutoff, invalid settings, and Beat registration with fakes. |
| [`Makefile`](../Makefile) | Makes `make eval` generate and score the Phase 2 fictional set; sentiment evaluation is still planned. |
| [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) | Regenerates the metric file and runs the Phase 2 PostgreSQL smoke after the existing Phase 1 smoke. |
| [`pyproject.toml`](../pyproject.toml) and [`uv.lock`](../uv.lock) | Pin the Presidio libraries and their resolved Python dependencies. |
| [`docs/adr/003-model-free-redaction.md`](adr/003-model-free-redaction.md) | Records why the model-free path was chosen and what it cannot prove. |
| [`TASKS.md`](../TASKS.md) | Six Phase 2 boxes and the Status log record acceptance of the synthetic scope. |

The existing `reviews` table already had nullable `raw_text` and
`redacted_text` fields from Phase 0, so Phase 2 added **no Alembic migration**.
The real `eval/data/reviews.csv` and mapped `upload_ready.csv` were never
included in this commit or smoke test.

## 9. Verification: what happened and what it proves

### Fast checks on Windows

From the repository root, with dependencies already installed:

```powershell
uv run --offline ruff check .
uv run --offline mypy
uv run --offline pytest
npm.cmd run lint --prefix apps/web
npm.cmd run typecheck --prefix apps/web
uv run --offline python scripts/generate_synthetic_pii.py
uv run --offline python scripts/eval_redaction.py
git diff --exit-code -- eval/results/redaction.json
git check-ignore eval/data/reviews.csv eval/data/upload_ready.csv eval/data/synthetic_pii.csv
```

If `make` is installed, `make lint`, `make test`, and `make eval` name the same
quality/evaluation tasks. Direct `uv run` commands are the Windows alternative.
The generator writes only fictional data under ignored `eval/data/`. The
evaluator needs the Presidio libraries already installed; it downloads no
language model. The `git diff` check proves regeneration agrees with the
committed result. Do not run `docker compose up` on this laptop just to study
Phase 2.

At Phase 2 acceptance, local Ruff, mypy, pytest (**38 passed**), ESLint, and
TypeScript checks passed. The result file regenerated without a diff. The
Starlette test-client deprecation warning was non-failing and is unrelated to
redaction. The raw and mapped Kaggle CSVs and the generated fictional CSV
remained Git ignored.

### Hosted PostgreSQL smoke check

The CI Compose job starts the stack on a GitHub runner, applies migrations,
and runs [`phase1_smoke.py`](../scripts/phase1_smoke.py) followed by
[`phase2_smoke.py`](../scripts/phase2_smoke.py). The Phase 2 script uses
fictional text and checks:

1. `ingest_review()` writes a row with both raw and redacted text. The planted
   name and email are absent from the redacted copy.
2. A primary tenant's 31-day-old raw review is cleared by a 30-day purge.
3. A 29-day-old review is kept.
4. An old review belonging to a second tenant is kept when the purge targets
   only the first tenant.
5. The protected text remains after raw-text deletion, and a repeat purge
   changes zero additional rows.

The owner showed a green GitHub Actions run for implementation commit
`be7b3bf`; the configured CI includes this smoke step. We could not retrieve
private CI job logs through the available GitHub connector, so the green run
and checked-in workflow are the evidence recorded in the Status log. This
script tests the purge **function** on PostgreSQL. It does not wait for Beat
to fire by itself or use the real Kaggle dataset.

### What each test layer is good at

| Layer | What it proves | What it cannot prove |
|---|---|---|
| Python unit tests with fakes | Recognition of planted values, safe text surviving, SQL filters and UTC cutoff, fail-closed insert path, Beat configuration. | A real database transaction, a full day of scheduling, or real-world detection quality. |
| Synthetic evaluator | Reproducible exact-span counts on the committed fictional fixture design. | Privacy on unseen real reviews. |
| Hosted Compose smoke | The selected synthetic insert/purge cases work with real PostgreSQL in the built stack. | Every tenant/role path, backup deletion, all PII formats, or unattended daily operation over time. |

## 10. Problems and decisions we can actually document

| What happened | Why it mattered | How it was handled |
|---|---|---|
| Presidio's usual NLP setup could try to obtain a spaCy model. | The owner's low-spec laptop must not download ML models, and offline tests must stay lightweight. | The implementation uses `NoOpNlpEngine` with built-in and custom pattern recognizers. ADR 003 documents the detection trade-off. No local ML model was downloaded. |
| Pattern matching is weaker for unknown names and locations. | A perfect score on hand-written examples would be misleading if presented as a real-world safety guarantee. | The JSON result labels its narrow scope; the ADR and this guide say the Kaggle file is still not approved for API upload. Broader evaluation/model-backed recognition is follow-up work. |
| Local Docker was prohibited. | Unit tests could not prove PostgreSQL purging or tenant filtering by themselves. | A synthetic smoke script ran through hosted Compose CI. The laptop ran only offline Python and web checks. |
| The first local `git commit` attempt reported `.git/index.lock: Permission denied`. | The tool sandbox could not write Git metadata, even though source files were staged. | We retried that specific commit with the required repository-write approval, then pushed it. This was an environment permission issue, not a redaction failure. |
| Public GitHub API and the GitHub connector returned 404 for the private repository's Actions run. Browser inspection also stopped because Computer Use could not verify the current URL. | We could not read detailed private job logs from that session. | We left the Phase 2 boxes open until the owner supplied a screenshot showing the green run for `be7b3bf`, then repeated local checks and recorded the acceptance evidence. |
| Git warned that LF would become CRLF in the Windows working copy. | Windows and Git represent line endings differently. | `git diff --check` stayed clean; this warning was not a failed test. |

No complete series of intermediate Phase 2 test-failure logs is preserved in
the repository. The table records observed obstacles and decisions; it does
not invent stack traces or claim a bug was fixed when the evidence does not
show one.

## 11. The honest privacy boundary

Phase 2 checks three useful properties: supported fictional PII is removed
from the redacted copy, a redaction exception prevents insertion, and an old
raw database copy can be cleared without erasing the protected copy. Those
properties make a stronger foundation for later analysis.

They do **not** establish that every real review is safe:

- The recognizer is pattern-only and English-focused. It can miss unfamiliar
  names, locations, spelling, languages, or PII types.
- Raw bytes exist briefly in HTTP processing and Redis staging. The database
  also keeps `raw_text` until a later scheduled purge.
- The hosted smoke calls the purge function directly. It does not prove that
  a real deployment's scheduler runs every day or that all backups expire.
- The broad tenant-isolation matrix and restricted database role are Phase 9
  work. Tenant-scoped SQL here is valuable but not the complete security proof.
- No sentiment, embedding, LLM call, report, or UI export is implemented by
  Phase 2. Future code must use only `redacted_text` for those stages.

**Keep your downloaded Kaggle reviews in ignored `eval/data/`. Do not upload
them to this development API or a hosted service yet.** The 12,495 mapped
rows from Phase 1 are a local transformation count, not a Phase 2 privacy
evaluation. A broader representative redaction evaluation is needed before
real reviews are ingested.

## 12. Questions an interviewer might ask

**1. Why did you add redaction in `ingestion.py`?** It is the shared insert
path created in Phase 1. Putting the call there means future normalized
sources also pass through it before storage. A separate upload-only redaction
path could be accidentally bypassed by a store adapter.

**2. Is `raw_text` ever stored?** Yes. The database temporarily stores both
columns, and Redis briefly stages the original upload. The default retention
setting makes old database raw text eligible for purge after 30 days. I would
not claim that the system never receives or stores raw text.

**3. Why use Presidio with a no-op NLP engine?** It supplies structured PII
recognizers and an anonymizer without downloading a model on the owner's
laptop. We added narrow local patterns. The cost is weaker coverage of
arbitrary names and locations, which is why the result is explicitly scoped
to fictional examples.

**4. What happens if the redactor crashes?** The shared insert constructs
redacted values before calling the database insert. A redaction exception
stops that batch from being inserted; the worker retries and can mark the job
failed with a generic message. A unit test proves no `INSERT` was issued in
that failure case.

**5. What do precision and recall mean in your result?** On the hand-written
set, precision asks how many detected exact spans match the answer key, and
recall asks how many expected exact spans were found. The committed JSON gives
their counts and calculation. It is not a general PII-leakage rate.

**6. Why compare exact character positions instead of just finding a word?**
A detector that hides only part of a phone number or tags a different piece
of text should not get credit for the expected entity. The evaluator compares
entity type plus start and end position.

**7. Why is the raw-text purge idempotent?** Its SQL matches only rows whose
`raw_text` is still present. After it sets that field to `NULL`, the same row
will not match again. The hosted smoke checks the second call changes zero
rows.

**8. Does "30-day retention" mean deletion exactly 30 days after arrival?**
No. The cutoff uses the database row's `created_at`, and Beat is configured
to run daily. A row becomes eligible once older than 30 days and is removed
when a successful scheduled run reaches it. It may be retained longer if
scheduling or processing fails.

**9. Did you prove the scheduled job runs by itself?** We proved its daily
Beat registration in a unit test and its SQL effect against PostgreSQL in a
hosted smoke call. We did not watch a real day pass or record an automatic
Beat-triggered purge in a deployed environment.

**10. Why was no Alembic migration necessary?** Phase 0 already defined
nullable `raw_text` and `redacted_text` columns in `reviews`. Phase 2 changed
the processing code and scheduled task, not the database structure.

**11. Can the Kaggle dataset now be uploaded?** No. We mapped its columns
locally, but our redaction evaluation uses a tiny fictional set. The current
recognizer can miss real names and other details. We need broader evidence
before using real review data.

**12. How does this help Phase 3?** A sentiment classifier should receive
only `redacted_text`, keeping analysis separate from raw personal details.
Phase 2 prepares that boundary, but Phase 3 still must implement classifiers
and measure them on a genuinely labeled holdout.

## 13. A learning path for your editor

1. Read sections 1–3 and draw the two arrows yourself: **upload → redactor
   → database**, and **Beat → purge → database**.
2. Open [`Review`](../apps/api/reviewpulse_api/models/tables.py) and find
   `raw_text`, `redacted_text`, `created_at`, and `tenant_id`. Say what each
   one does without reading this guide.
3. Follow the Phase 1 worker into [`ingestion.py`](../apps/api/reviewpulse_api/services/ingestion.py).
   Point to the exact line where `redactor.redact(...)` runs before SQL insert.
4. Read [`presidio.py`](../packages/ml/reviewpulse_ml/redaction/presidio.py)
   in this order: `ENTITY_TYPES`, custom recognizers, `_results`, `detect`,
   `redact`. Use one fictional sentence to explain each method.
5. Read [`purge.py`](../apps/api/reviewpulse_api/workers/purge.py) beside
   [`test_purge.py`](../apps/api/tests/test_purge.py). Predict which old/new
   rows should match before looking at the assertions.
6. Run the offline generator and evaluator commands in section 9. Open the
   committed JSON and calculate precision and recall yourself from its
   counts. Then explain why those values cannot describe the Kaggle file.
7. Rehearse questions 2, 5, 8, 9, and 11. A strong answer gives both the
   tested behavior and the limit of the evidence.

**Phase 2 is complete for its synthetic acceptance criteria.** That is a
useful, specific result. It is not a certification that all real personal
data is detected or that Phase 3 has begun.
