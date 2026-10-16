# Phase 1 study guide: review ingestion

This guide explains what Phase 1 built, how it uses the Phase 0 foundation, how
we verified it, and how to discuss its limits in an interview. Read it alongside
the [Phase 0 guide](PHASE_0_STUDY_GUIDE.md), [build plan](../TASKS.md), and
[ADR 002](adr/002-phase-1-development-ingestion.md).

**Time boundary:** Phase 1 was accepted on 2026-10-14 using fictional reviews.
At that point the shared insert stored `raw_text` and left `redacted_text` empty.
Phase 2 subsequently added redaction before insert and a raw-text purge. The
current code therefore differs at that one step; this guide identifies both
versions. Phase 3 sentiment classification has not started. The downloaded
Kaggle reviews have only been mapped locally, not uploaded or verified as safe
to ingest.

## 1. The answer in one minute

> ReviewPulse Phase 1 added a tenant-scoped CSV/JSON upload API. FastAPI limits
> and validates the request, turns valid rows into one `NormalizedReview`
> shape, records an `ingest_jobs` row, briefly stages the upload in Redis, and
> queues a Celery task containing only IDs. The worker processes batches into
> PostgreSQL through a shared `ON CONFLICT DO NOTHING` insert. A unique index
> on tenant, source, and external review ID makes repeat or overlapping uploads
> safe. The API returns a job ID immediately, and a separate endpoint reports
> progress. Offline tests cover parsing, API errors, and worker behavior; a
> hosted Compose smoke test proved the full fictional-data flow on PostgreSQL.

This is an **ingestion** milestone. It does not classify sentiment, cluster
themes, sync a live app store, provide production authentication, or establish
that arbitrary real review text is free of personal information.

## 2. The small set of concepts you need first

| Concept | Meaning in this project |
|---|---|
| HTTP API / FastAPI | The API receives upload requests and answers with a job record; it does not wait for all rows to be inserted. |
| Pydantic | Types and validates settings and the API's response shape. Row validation is deliberately implemented in `upload_parser.py` so one bad row does not reject every good row. |
| `NormalizedReview` | A frozen Python data object with the common fields that all future sources must supply. It is an in-memory contract, not a database row. |
| SQLAlchemy / PostgreSQL | SQLAlchemy builds the database statements; PostgreSQL stores reviews and enforces the unique identity index. |
| Alembic | Phase 0 created the schema and its review identity index as versioned migrations. Phase 1 uses those existing migrations; it did not create a new table. |
| Redis | Briefly holds accepted upload bytes and carries Celery task messages. These are different uses of the same service. |
| Celery worker | Runs the slower database insertion after the HTTP response has been sent. |
| Celery Beat | The scheduler container existed in Phase 0 but did not schedule Phase 1 upload work. The upload route queues work directly. |
| Idempotency | Repeating the same input does not add another review with the same tenant, source, and external ID. The database index is the final guard. |
| Tenant | A customer/account scope. Phase 1 uses one configured development tenant per token; full user authentication and isolation testing are later work. |

The local `.venv` prompt `(reviewpulse)` means PowerShell activated the
project's Python virtual environment. It is a label, not an error and not a
running ReviewPulse server. `uv run` can select that environment without
manually activating it. `Set-ExecutionPolicy -Scope Process ...` changed only
that PowerShell process so `Activate.ps1` could run.

## 3. How Phase 1 connects to Phase 0

| Phase 0 supplied | Phase 1 used it for |
|---|---|
| `apps/api/reviewpulse_api/main.py` and `/health` | Mounting the versioned `/api/v1/ingest` router in the FastAPI app. |
| Pydantic settings | Reading database, Redis, and development-session configuration from environment variables. |
| `tenants`, `reviews`, and `ingest_jobs` tables | Associating a submission and its reviews with one tenant and recording counts and safe errors. |
| Unique `reviews (tenant_id, source, external_review_id)` index | The conflict target for idempotent inserts. |
| Database session and RLS groundwork | Setting `app.tenant_id` per transaction and filtering job reads by tenant. This is groundwork, not a full Phase 9 isolation proof. |
| Redis, API, worker, Beat, web, and database Compose services | Running the API → Redis → worker → PostgreSQL path in hosted CI. Beat and web are healthy stack members, not participants in an upload. |
| Locked Python/web tooling and CI | Running lightweight offline tests locally and a real six-service smoke check on GitHub Actions. |

The important architectural step is that Phase 0 supplied **capacity and
constraints**; Phase 1 made one business workflow use them. The web app was
still a minimal shell. The upload endpoint was called by tests/scripts, not a
finished dashboard.

## 4. Architecture and one upload's journey

```mermaid
flowchart LR
    C[CSV or JSON caller] -->|POST upload| A[FastAPI route]
    A --> T[Development session tenant]
    A --> P[Bounded parser]
    P -->|valid normalized rows| J[(PostgreSQL ingest_jobs)]
    P -->|safe row errors| J
    A -->|accepted bytes, one-hour TTL| R[(Redis staging)]
    A -->|job ID and tenant ID| Q[Celery broker in Redis]
    Q --> W[Celery worker]
    W -->|load staged bytes| R
    W -->|parse and batch insert| V[(PostgreSQL reviews)]
    W -->|final counts and status| J
    C -->|GET job ID| A
    A --> J
```

1. The caller sends `POST /api/v1/ingest/upload` with `Content-Type: text/csv`
   or `application/json` and a development bearer token. The tenant comes from
   the token's server-side configuration, not a URL, header, CSV column, or JSON
   field supplied by the caller.
2. The route rejects unsupported media types and stops reading when the body
   exceeds 20 MiB. `parse_upload()` decodes UTF-8 (including a UTF-8 BOM),
   requires the CSV `review_text` header or a JSON array/`reviews` array, and
   caps the input at 20,000 rows.
3. It validates each row. Valid rows become `NormalizedReview` objects; bad
   rows become `{row, field, reason}` entries with generic reasons. A bad row
   does not discard the valid rows. The route inserts an `ingest_jobs` record
   with initial counts. If every row is bad, it marks the job `completed`
   immediately and does not queue a worker.
4. For a job with valid rows, the route stores the original accepted upload
   bytes in Redis with a one-hour TTL, then sends `(job_id, tenant_id)` to
   Celery. It returns HTTP **202 Accepted** and a job ID. A 202 means queued,
   not inserted. If staging/queue submission fails, the route reports a safe
   503 error and tries to mark the job failed and delete the staged payload.
5. The worker locks the job row with `SELECT ... FOR UPDATE`. This serializes
   two deliveries of that same job. It loads the staged bytes, parses them
   again, and writes valid reviews in batches of 500 through the shared insert
   service. The review writes and final job counts commit together. A repeated
   delivery of a completed job is a no-op; expired staging marks the job failed.
6. `GET /api/v1/ingest/jobs/{id}` reads the job for the session tenant. The
   caller polls until `completed` or `failed`. A job belonging to another
   tenant is hidden behind a 404 response.

The worker sets `processing` inside the same transaction as the inserts. A
separate status request may still see `queued` until that transaction commits;
do not treat `processing` as a guaranteed visible progress update.

**Current Phase 2 change:** immediately before the SQL insert, the shared
service now fills `redacted_text` via a local Presidio redactor. In the
original Phase 1 commit, it stored `raw_text` and left `redacted_text=None`.
The Phase 2 purge later clears old `raw_text`. The Phase 1 queue, parser, and
idempotency flow stayed the same. See [ADR 003](adr/003-model-free-redaction.md)
for why this still does not authorize real-review upload.

### A small fictional example

```csv
review_text,rating,date,app_version,language,external_review_id
The demo screen is clear,5,2026-10-01,1.2,en,demo-1
The demo button failed,9,2026-10-02,1.2,en,demo-2
```

The first row is eligible for insertion. The second is rejected because a
rating must be 1–5. The job would report two received rows, one rejected row,
and a safe error for row 2. The inserted count becomes available only after
the worker finishes. This example is explanatory, not a live run or an
evaluation metric.

## 5. Validation, normalization, and identity

[`upload_parser.py`](../apps/api/reviewpulse_api/services/upload_parser.py)
keeps request validation independent of PostgreSQL and Redis. That is why its
tests run offline.

| Input | Rule / result |
|---|---|
| `review_text` | Required nonempty string, trimmed; at most 10,000 characters. |
| `rating` | Optional integer from 1 to 5; booleans and out-of-range values are rejected. |
| `date` | Optional ISO-style timestamp; timezone-aware values are converted to UTC, and a date without timezone is treated as UTC. |
| `app_version`, `language` | Optional strings, bounded to 100 and 32 characters respectively. |
| `external_review_id` | Optional string, bounded to 255 characters. |
| CSV/JSON | CSV needs `review_text` as a header. JSON may be an array or an object containing a `reviews` array. Empty uploads, malformed structures, bad UTF-8, oversized uploads, and excess rows fail at request level. |

If `external_review_id` is missing, the parser serializes review text, rating,
normalized date, app version, and language into a stable value, then computes
a SHA-256 ID prefixed `sha256:`. This is a **stable identity**, not encryption or
anonymization. Altering one of those fields changes the hash and may create a
new review identity. A supplied ID is used as given.

All upload rows get `source="upload"`. Future Google Play and Apple adapters
must produce the same `NormalizedReview` fields with their own source names.
The database unique key includes `tenant_id`, `source`, and
`external_review_id`, so identical store IDs in different tenants or sources
do not collide. The insert uses PostgreSQL `ON CONFLICT DO NOTHING` and
`RETURNING reviews.id`. Inserted rows are counted from returned IDs;
duplicates are `valid rows - inserted rows`. That database rule handles both a
repeat upload and two workers racing to insert the same review IDs.

## 6. Tenant and privacy boundary

The owner chose a **development-only** session because Phase 9 will select and
integrate a real authentication provider. `INGEST_DEV_MODE` defaults to false.
When explicitly enabled, a configured secret of at least 32 characters maps
to exactly one `INGEST_DEV_TENANT_ID`. The token is a `SecretStr` and compared
with `compare_digest`. The same dependency protects upload and job lookup.
Tests prove a caller's `?tenant_id=999` does not pick the tenant.

Each route/worker transaction sets `app.tenant_id` and queries by tenant.
Phase 0 created RLS policies, but the Compose database user has elevated
privileges. The current tests do **not** prove complete RLS enforcement or an
every-endpoint tenant isolation matrix; those are Phase 9 work. A development
token is not a production user session or role system.

The API and worker return generic errors rather than review text or exception
messages. Celery arguments contain IDs; upload bytes reside temporarily in
Redis under a TTL. In Phase 1 the review table held raw text with no automatic
redaction or purge, which is why all live tests used fictional reviews.
Phase 2 added redaction and retention, but its no-model recognizer was measured
only on a small fictional set. **Keep the real Kaggle file local and do not
upload it to this API or a hosted service yet.**

## 7. The files and why they exist

This list covers the files Phase 1 added or changed. The complete Phase 0
foundation map is in the [Phase 0 guide](PHASE_0_STUDY_GUIDE.md).

| Path | Responsibility |
|---|---|
| [`packages/ml/reviewpulse_ml/interfaces.py`](../packages/ml/reviewpulse_ml/interfaces.py) | Shared `NormalizedReview` and `ReviewSource` contracts; also reserves exact Redactor, classifier, and LLM interfaces for later stages. |
| [`packages/ml/reviewpulse_ml/fakes.py`](../packages/ml/reviewpulse_ml/fakes.py) | Deterministic classifier/redactor/LLM substitutes for offline tests; not production processors. |
| [`packages/ml/tests/test_interfaces.py`](../packages/ml/tests/test_interfaces.py) | Proves the frozen review shape and fake implementations match the contracts. |
| [`apps/api/reviewpulse_api/services/upload_parser.py`](../apps/api/reviewpulse_api/services/upload_parser.py) | CSV/JSON decoding, limits, per-row validation, normalization, and missing-ID hashes. |
| [`apps/api/reviewpulse_api/services/upload_store.py`](../apps/api/reviewpulse_api/services/upload_store.py) | Short-lived Redis payload staging keyed by job ID. |
| [`apps/api/reviewpulse_api/services/ingestion.py`](../apps/api/reviewpulse_api/services/ingestion.py) | The shared batch/single-review insert using PostgreSQL conflict handling; Phase 2 later added the redaction call here. |
| [`apps/api/reviewpulse_api/routers/ingest.py`](../apps/api/reviewpulse_api/routers/ingest.py) | Upload and job-status endpoints, response schema, queue submission, and safe HTTP failures. |
| [`apps/api/reviewpulse_api/workers/ingest.py`](../apps/api/reviewpulse_api/workers/ingest.py) | Celery task, locked job processing, retries, final counts, and staged-payload cleanup. |
| [`apps/api/reviewpulse_api/core/db.py`](../apps/api/reviewpulse_api/core/db.py) | SQLAlchemy engine/session and transaction-local tenant context. |
| [`apps/api/reviewpulse_api/core/tenancy.py`](../apps/api/reviewpulse_api/core/tenancy.py) | Disabled-by-default development bearer-token dependency. |
| [`apps/api/reviewpulse_api/core/errors.py`](../apps/api/reviewpulse_api/core/errors.py) | Consistent `{error: {code, message}}` HTTP failures without request content. |
| [`apps/api/reviewpulse_api/core/config.py`](../apps/api/reviewpulse_api/core/config.py) and [`.env.example`](../.env.example) | Typed development-session, Redis, and database settings plus a non-secret example. |
| [`apps/api/reviewpulse_api/main.py`](../apps/api/reviewpulse_api/main.py) | Registers the Phase 1 router and error handlers on the Phase 0 FastAPI app. |
| [`apps/api/reviewpulse_api/workers/celery_app.py`](../apps/api/reviewpulse_api/workers/celery_app.py) | Registers upload tasks; Phase 2 later added the purge task and Beat schedule. |
| [`apps/api/tests/test_upload_parser.py`](../apps/api/tests/test_upload_parser.py) | Offline validation, hashing, size-limit, and mixed-row tests. |
| [`apps/api/tests/test_ingest_routes.py`](../apps/api/tests/test_ingest_routes.py) | In-process HTTP tests with fake DB, Redis store, tenant dependency, and queue. |
| [`apps/api/tests/test_worker_ingest.py`](../apps/api/tests/test_worker_ingest.py) | Offline repeated-delivery and expired-staging tests. |
| [`apps/api/tests/test_ingestion.py`](../apps/api/tests/test_ingestion.py) | Checks SQL conflict semantics and batch counts with a fake session; Phase 2 extended it for redaction. |
| [`apps/api/tests/test_tenancy.py`](../apps/api/tests/test_tenancy.py) | Checks development token configuration and tenant derivation. |
| [`apps/api/tests/test_load_kaggle.py`](../apps/api/tests/test_load_kaggle.py) | Tests column mapping with fictional source CSVs. |
| [`scripts/load_kaggle.py`](../scripts/load_kaggle.py) and [`scripts/__init__.py`](../scripts/__init__.py) | Local source-to-upload CSV conversion; the package marker makes script imports easy in tests. |
| [`scripts/phase1_smoke.py`](../scripts/phase1_smoke.py) | Hosted end-to-end checks against real PostgreSQL, Redis, API, and worker using fictional reviews. |
| [`docs/adr/002-phase-1-development-ingestion.md`](adr/002-phase-1-development-ingestion.md) | Explains the temporary token, Redis staging, security limits, and rejected alternatives. |
| [`docker-compose.yml`](../docker-compose.yml), [`apps/api/Dockerfile`](../apps/api/Dockerfile), [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) | Pass settings and locked code to services, then run the hosted stack and smoke script. |
| [`pyproject.toml`](../pyproject.toml) and [`TASKS.md`](../TASKS.md) | Record Python dependencies/quality config and the Phase 1 acceptance history. |

The local `eval/data/reviews.csv` and `eval/data/upload_ready.csv` were
**owner-provided/generated data**, not source files added to Git. `.gitignore`
excludes both. No real review rows belong in tests, docs, or a commit.

## 8. Your Kaggle dataset and the mapping you performed

Your downloaded CSV header was:

```text
reviewId,userName,userImage,content,score,thumbsUpCount,reviewCreatedVersion,at,replyContent,repliedAt,sortOrder,appId
```

[`load_kaggle.py`](../scripts/load_kaggle.py) reads only the columns needed
for upload. It maps `content → review_text`, `score → rating`, `at → date`,
`reviewCreatedVersion → app_version`, and `reviewId → external_review_id`.
There is no source language column, so `language` is blank. `userName`,
`userImage`, replies, vote counts, sort order, and app ID are omitted from the
upload file. The mapper preserves review text in the generated local CSV; it
does **not** redact, validate, insert, or send it anywhere.

You ran the mapper and reported `Mapped 12495 rows to
eval\data\upload_ready.csv`; the output header was
`review_text,rating,date,app_version,language,external_review_id`. That number
is a transformation count, **not** 12,495 accepted or inserted reviews. The
separate Phase 1 acceptance smoke test used fictional rows. You also checked
that the raw and mapped CSVs are Git ignored. Preserve both under `eval/data/`
for private local inspection and check the dataset terms before any public use.

## 9. How verification worked without loading your laptop

### Offline local gate (Windows PowerShell)

From the repository root, after dependencies have already been installed:

```powershell
uv run --offline ruff check .
uv run --offline mypy
uv run --offline pytest
npm.cmd run lint --prefix apps/web
npm.cmd run typecheck --prefix apps/web
```

`make lint` and `make test` represent these checks in the Makefile. If `make`
is not installed on Windows, use the direct commands above. The first three
need no PostgreSQL, Redis, network, or ML model download because tests use
fakes and in-process HTTP calls. `npm.cmd` avoids PowerShell's `npm.ps1`
execution-policy issue. A fresh dependency installation can still need the
network; `--offline` describes these already-installed verification runs.

At Phase 1 acceptance, the Status log records passing Ruff, mypy, pytest
(30 tests), ESLint, and TypeScript checks. The present suite also includes
Phase 2 tests, so its current count is different. The small parser/route/worker
tests are **not** a substitute for a live database: their fake sessions cannot
prove that PostgreSQL actually rejects duplicates.

### Hosted Compose smoke check

The [successful Phase 1 Actions run](https://github.com/Eternal-coder27/ReviewDecoder/actions/runs/38528120762)
used a hosted runner because the Windows laptop was not to run Docker Compose.
The workflow validated Compose, started six services, applied migrations,
checked the Phase 0 stack, then invoked
`python scripts/phase1_smoke.py` inside the API container. The script:

1. Creates a fictional test tenant.
2. Uploads 12,000 fictional valid CSV rows; waits for job completion; checks
   all were inserted and none rejected.
3. Uploads that CSV again; checks zero new rows and 12,000 duplicates.
4. Uploads one valid and one invalid row; checks one insertion, one rejection,
   and a generic row-2 rating error.
5. Submits two overlapping jobs containing the same 100 new fictional rows;
   checks only 100 total insertions and 100 duplicate observations.
6. Checks the tenant's final review count is 12,101. It prints only a summary,
   never the token or review text.

That proves the synthetic end-to-end path worked on that hosted database. It
does **not** measure throughput, p95 latency, arbitrary file compatibility,
real-data safety, or complete tenant isolation. Today the CI workflow also
runs a separate Phase 2 purge check; that later check was not part of the
original Phase 1 acceptance evidence.

### How to inspect the evidence

Open the Phase 1 Actions run, inspect `lint-test-migrate` and `compose-smoke`,
then compare the smoke step with [`phase1_smoke.py`](../scripts/phase1_smoke.py).
Read the test names in `apps/api/tests/` to see which failures are handled with
fakes. A green run means its assertions passed, not that every future
production scenario has been tested.

## 10. Obstacles, decisions, and fixes we can verify

No complete transcript of every intermediate Phase 1 shell error is committed.
This table separates observed events and architectural problems from invented
stack traces.

| Event / problem | What it meant | How we handled it |
|---|---|---|
| Phase 1 needed a tenant for uploads before Phase 9 authentication. | Accepting a caller-supplied tenant would break the project security rule; leaving the route closed would prevent CI's end-to-end test. | The owner explicitly chose a development-only token. ADR 002 records the choice. It is disabled unless all required environment settings are configured. |
| The laptop was low-spec and local Docker was prohibited. | Offline fakes could test code paths but could not prove a live PostgreSQL conflict or full queue flow. | We ran Ruff, mypy, pytest, and web checks locally and used GitHub Actions Compose for the live six-service smoke. We did not start local Compose or download an ML model. |
| The downloaded CSV had Kaggle-specific headers, while the API expects `review_text`. | Sending that source CSV directly would fail the required-header check. | `load_kaggle.py` maps known source columns into the upload schema. Your local run reported 12,495 transformed rows; it did not upload them. |
| The prompt showed `(reviewpulse)` after activation. | This was the virtual environment name added to PowerShell's prompt, not an application status or error. | We identified it as the local Python environment. `uv run --offline ...` remains the simple way to run checks. |
| Invalid rows and malformed files could expose sensitive input in errors. | Echoing a failed row or exception into a response, job JSON, or log would leak review text. | The parser emits only row number, field, and generic reason. The route and worker use generic queue/processing failure messages. Tests plant an address in failing input and assert it is absent from responses. |
| A worker can receive a task twice, two uploads can overlap, or Redis staging can expire. | A naive insert could duplicate reviews; an expired payload could leave a job stuck. | Job-row locking and completed-job checks address repeated delivery. The database unique index plus `ON CONFLICT DO NOTHING` addresses duplicate identities across jobs. Expired staging marks a job failed. Offline tests and the hosted overlap smoke cover these paths. |
| A Phase 1 dataset-handoff documentation push was interrupted before the laptop-shutdown continuation. | The local branch briefly had a committed doc change ahead of `origin/main`; this was not an ingestion failure. | On resumption, we checked the staged files, then pushed the pending documentation commit along with later Phase 2 work. |

The Phase 0 setup issues with Windows `make`, the `npm.ps1` shim, dependency
caches, and initial migrations are documented in the [Phase 0 guide](PHASE_0_STUDY_GUIDE.md#10-problems-encountered-and-fixes).

## 11. What you can claim, and what you should not claim

| Claim | Evidence / limit |
|---|---|
| "We accept bounded CSV and JSON review uploads." | Parser and route tests plus the hosted CSV smoke. The API validates `Content-Type`; this is an API capability, not a finished UI. |
| "Bad rows do not abort valid rows." | Unit test, route test, and hosted mixed-row smoke. Request-level malformed files still fail as a whole. |
| "Re-uploading the same review IDs creates no additional rows." | Unique database index, `ON CONFLICT DO NOTHING`, and the hosted repeat/overlap smoke. Changing identity fields for a generated hash can create a new identity. |
| "The upload endpoint is tenant scoped." | Development-token dependency and tenant-filtered job queries. Production authentication, restricted DB role, and full endpoint isolation matrix remain Phase 9. |
| "The owner mapped 12,495 Kaggle rows." | Local mapper output reported by the owner. It does not prove those rows passed validation or entered PostgreSQL. |
| "The pipeline is private for all real reviews." | **Do not claim this.** Phase 1 used fictional data; Phase 2's pattern-only redaction has limited synthetic evidence and may miss real-world PII. |
| "We measured upload speed." | **TBD (run make load)**. The smoke checks correctness, not load-test throughput or p95. |

## 12. Interview questions and answers

**1. Why does the API return 202 instead of waiting for all rows?** The API
validates and queues a potentially long-running operation, then returns a job
ID. The caller polls the status endpoint. This avoids tying a long database
batch to an HTTP request timeout, but requires durable job state and clear
failure statuses.

**2. Why parse twice, once in the route and once in the worker?** The route
must reject bad requests and record row errors before returning. The worker
loads the short-lived accepted payload and rebuilds normalized objects before
database insertion. The job and review counts are committed together. The
trade-off is extra parsing work, which is acceptable for the bounded uploads
but would need profiling before a scale claim.

**3. Why stage upload bytes in Redis instead of putting them in Celery
arguments?** The task message carries only job and tenant IDs. Redis staging
has an explicit one-hour TTL and can be deleted after processing. Broker
messages or task logs should not become an accidental long-lived copy of raw
reviews. Redis still temporarily contains sensitive text, so it must be
treated as part of the privacy boundary.

**4. Why is `ON CONFLICT DO NOTHING` needed if the worker checks job status?**
The status check protects repeated delivery of *one job*. Two different jobs
can contain the same review, and can run concurrently. Only the database
unique index and conflict-safe insert can reliably resolve that race.

**5. How are duplicate counts calculated?** PostgreSQL returns the IDs it
actually inserted. The service counts those IDs and subtracts from the number
of valid normalized rows. A rejected row is separate from a duplicate: it
never reaches the insert.

**6. What is the difference between an external ID and a content hash?** A
store may supply a stable review ID. For an upload without one, the parser
hashes canonicalized review fields to create a repeatable fallback. The hash
is an identity aid, not proof two differently edited reviews came from the
same person and not an anonymization method.

**7. Does adding `tenant_id` to the query make the API fully multi-tenant
secure?** It enforces the current application's tenant filter, and the tenant
comes from a configured development token. Phase 9 must add real sessions,
roles, a restricted PostgreSQL role, and an automated isolation matrix. The
elevated Compose DB user means existing smoke tests do not prove RLS blocks a
forgotten application filter.

**8. What happens if Redis or the worker is unavailable?** If queuing fails,
the route returns a generic 503 and attempts to mark the job failed and clear
staging. If staged data expires before processing, the worker records a failed
job. A processing exception is retried with backoff up to the configured
limit, then the job is marked failed with a generic reason.

**9. Can you say the Kaggle dataset was ingested?** No. We verified its header
mapping and produced an ignored local upload-format CSV. We did not send
those real reviews through the API or count them as accepted database rows.

**10. What did the end-to-end smoke prove that unit tests could not?** It
started the services, applied migrations, sent HTTP requests, exercised Redis
and Celery, and checked PostgreSQL counts under repeat and concurrent uploads.
Fake sessions are fast and offline but cannot prove the actual database's
unique-index behavior.

**11. How did Phase 2 change this workflow?** The shared insert path now
redacts before writing `redacted_text` and fails the insert if redaction fails.
A scheduled task purges `raw_text` after the configured retention period. This
does not make the small synthetic detector evaluation a real-world guarantee.

**12. Why one normalized object for uploads and future store sync?** Parsing
and source adapters can each translate their source into `NormalizedReview`.
The insertion, redaction, sentiment, and theme stages can then share one
contract and database schema instead of carrying source-specific columns
through the whole pipeline.

## 13. A study route you can follow in the editor

1. Revisit the [Phase 0 guide](PHASE_0_STUDY_GUIDE.md) until you can sketch
   the six services and explain the review unique index.
2. Read `NormalizedReview` in [`interfaces.py`](../packages/ml/reviewpulse_ml/interfaces.py),
   then trace one CSV row through [`upload_parser.py`](../apps/api/reviewpulse_api/services/upload_parser.py).
   Predict which fields are retained and how a missing ID is generated.
3. Read [`tenancy.py`](../apps/api/reviewpulse_api/core/tenancy.py), then
   [`ingest.py` router](../apps/api/reviewpulse_api/routers/ingest.py). Find
   where the tenant comes from, where the 202 is returned, and how an all-bad
   upload avoids a worker task.
4. Read [`upload_store.py`](../apps/api/reviewpulse_api/services/upload_store.py)
   and [`ingest.py` worker](../apps/api/reviewpulse_api/workers/ingest.py).
   Sketch the job states `queued → processing → completed` and the failure
   branches. Explain why the Celery message contains IDs rather than bytes.
5. Read the conflict statement in [`ingestion.py`](../apps/api/reviewpulse_api/services/ingestion.py)
   beside the [review index migration](../apps/api/alembic/versions/0002_review_identity_index.py).
   Explain the repeat-upload and overlapping-worker cases aloud.
6. Compare the fake tests with the [hosted smoke script](../scripts/phase1_smoke.py).
   State which checks need PostgreSQL and which need only Python.
7. Rehearse the one-minute explanation and answer questions 4, 7, 9, and 10
   without opening the file. If you can clearly state both what passed and
   what remains unverified, you can defend Phase 1 in an interview.

**Phase 1 completion means its fictional-data ingestion acceptance test
passed.** It does not mean Phase 3 started or that the real dataset should be
uploaded.
