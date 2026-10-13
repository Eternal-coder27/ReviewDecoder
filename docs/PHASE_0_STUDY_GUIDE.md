# ReviewPulse Phase 0: Foundations study guide

**Scope:** the eight checked Phase 0 items in [`TASKS.md`](../TASKS.md). This guide describes the repository at commit `12af34d` plus the guide itself. Phase 1 has not started.

**Verified state:** GitHub Actions [run 38439784072](https://github.com/Eternal-coder27/ReviewDecoder/actions/runs/38439784072) completed successfully with both `lint-test-migrate` and `compose-smoke` green. The first job checked source quality, offline tests, and a real PostgreSQL migration. The second built and started the six-service Compose stack on a hosted runner, checked its endpoints and database objects, then removed that temporary stack. This is a **foundation smoke test**, not proof that ingestion, redaction, model quality, or tenant access control works end to end.

## Contents

1. [The idea in one minute](#1-the-idea-in-one-minute)
2. [Vocabulary and tools](#2-vocabulary-and-tools)
3. [What runs and how it connects](#3-what-runs-and-how-it-connects)
4. [A request's path through the code](#4-a-requests-path-through-the-code)
5. [The database schema and its safety constraints](#5-the-database-schema-and-its-safety-constraints)
6. [Migrations: from Python definitions to PostgreSQL](#6-migrations-from-python-definitions-to-postgresql)
7. [How to run and verify Phase 0](#7-how-to-run-and-verify-phase-0)
8. [What each of the eight tasks delivered](#8-what-each-of-the-eight-tasks-delivered)
9. [Folder and file map](#9-folder-and-file-map)
10. [Problems encountered and fixes](#10-problems-encountered-and-fixes)
11. [What the checks prove and what remains planned](#11-what-the-checks-prove-and-what-remains-planned)
12. [Interview explanation and cross questions](#12-interview-explanation-and-cross-questions)
13. [A practical learning route](#13-a-practical-learning-route)

## 1. The idea in one minute

ReviewPulse is intended to turn app reviews into evidence-backed insight. **Phase 0 builds the place where that future workflow can run.** It defines one database shape for reviews from all sources, starts an API and a minimal web page, sets up a Redis-backed Celery worker and scheduler, and makes the stack reproducible with dependency lockfiles, migrations, tests, and CI.

There is no working review ingestion or model pipeline yet. A request to `GET /health` works; the web page displays a foundation message. The worker and scheduler start, but no business tasks are registered. The schema has columns for raw and redacted text, sentiment, embeddings, themes, drift, and usage; those columns do not imply that the corresponding processing is implemented. Keeping this distinction clear is central to an honest demo and interview.

The engineering principle is **one normalized schema**: upload, Google Play, and Apple adapters will eventually produce the same review shape, so downstream code can operate on a review without knowing its origin. [`ADR 001`](adr/001-normalized-schema.md) records that decision and its trade-offs.

## 2. Vocabulary and tools

| Term | In this project | Why it matters |
|---|---|---|
| Monorepo | API, web, ML package, infrastructure, tests, and docs in one Git repository | One change can update related contracts together. |
| API / FastAPI | Python HTTP application in `apps/api/reviewpulse_api` | Exposes `/health` now; versioned feature routes arrive later. |
| Pydantic Settings | Typed settings read from environment variables | Compose can supply service URLs without hardcoding hostnames in business code. |
| ORM / SQLAlchemy | Python classes representing tables and constraints | Gives the application a typed model of the intended schema. |
| Migration / Alembic | Ordered changes applied to a real database | Creates or changes PostgreSQL objects predictably on every environment. |
| PostgreSQL + pgvector | Relational database plus a vector data type | Holds normalized reviews and future embeddings; no embeddings are calculated yet. |
| Redis / broker | Queue transport used by Celery | Workers can later receive asynchronous jobs. |
| Celery worker / Beat | Task consumer / scheduled-task publisher | Processes and schedules later jobs; neither has Phase 0 business tasks. |
| Docker Compose | Declarative definition of the six local services | Runs the same container topology in hosted smoke verification. |
| CI | GitHub Actions jobs triggered by pushes and pull requests | Runs quality checks and a real stack smoke test independently of the low-spec laptop. |
| RLS | PostgreSQL row-level security | Database policy can restrict rows by tenant once an appropriate runtime role and authenticated tenant context are in place. |
| Idempotency | Repeating an ingestion operation should not create duplicate reviews | A unique index is ready; the conflict-safe insertion path is Phase 1. |
| Lockfile | Resolved, pinned dependency graph | `uv.lock` and `package-lock.json` make installation repeatable. |

## 3. What runs and how it connects

### The Phase 0 topology

```mermaid
flowchart LR
    browser[Browser or HTTP client]
    web[Next.js web :3000\nplaceholder page]
    api[FastAPI :8000\nGET /health]
    db[(PostgreSQL + pgvector :5432\nschema after migration)]
    redis[(Redis :6379\nCelery broker)]
    worker[Celery worker\nno business tasks yet]
    beat[Celery Beat\nno business schedule yet]
    ci[GitHub Actions runner]

    browser -->|GET /| web
    browser -->|GET /health| api
    api -. configured DATABASE_URL .-> db
    api -. configured REDIS_URL .-> redis
    worker -->|broker connection| redis
    beat -->|broker configuration| redis
    ci -->|build and smoke check| web
    ci -->|HTTP check| api
    ci -->|apply migration and inspect objects| db
```

**Read solid arrows as behavior exercised now.** The dotted API configuration arrows do not mean `/health` queries PostgreSQL or Redis. The page does not call the API yet, even though Compose supplies a `REVIEWPULSE_API_URL` variable. Celery does not ingest reviews yet. The CI runner applies the migration explicitly; simply starting Compose does not run it.

### What `docker-compose.yml` declares

| Service | Image or build | Starts when | Phase 0 behavior |
|---|---|---|---|
| `db` | `pgvector/pgvector:pg17` | Immediately | PostgreSQL database; `pg_isready` health check; named `postgres_data` volume. |
| `redis` | `redis:7.4-alpine` | Immediately | Queue broker; `redis-cli ping` health check. |
| `api` | [`apps/api/Dockerfile`](../apps/api/Dockerfile) | DB and Redis healthy | Runs Uvicorn on port 8000; `/health` is checked by Compose. |
| `worker` | Same Python image | DB and Redis healthy | Runs the Celery worker process; no ingestion task exists. |
| `beat` | Same Python image | DB and Redis healthy | Runs Celery Beat; no review polling schedule exists. |
| `web` | [`apps/web/Dockerfile`](../apps/web/Dockerfile) | API healthy | Serves the minimal Next.js page on port 3000. |

Compose service names are DNS names **inside** the Compose network. Thus the API receives `...@db:5432/...` and `redis://redis:6379/0`. From the host, the API and web are reached at `localhost:8000` and `localhost:3000`. Redis is internal to Compose in this file; it has no published host port. A named PostgreSQL volume preserves database files across ordinary `docker compose down`; the CI cleanup deliberately uses `down --volumes` because its database is disposable.

The Python image uses the locked Python dependencies and starts `uv run --no-dev --offline ...` inside each container. The web image installs from `package-lock.json`, builds the Next.js app, and starts it. `.dockerignore` files exclude local environments, Git history, caches, and `node_modules` from build contexts. This affects build size; it is separate from Git's `.gitignore`.

### Planned end-to-end review path

The later intended path is **source adapter → normalized review → database insert → redaction → sentiment → embedding/theme/drift → API/web**. Phase 0 supplies the schema and service slots for that path. The source adapters, conflict-safe insert, redaction, classifiers, theme generation, and user-facing data views are later phases. Do not draw the planned path as though it already runs.

## 4. A request's path through the code

Follow a real Phase 0 request: `GET http://localhost:8000/health`.

1. The `api` container runs Uvicorn with `reviewpulse_api.main:app` from [`main.py`](../apps/api/reviewpulse_api/main.py).
2. Importing that module calls `create_app()`. It obtains typed settings through [`get_settings()`](../apps/api/reviewpulse_api/core/config.py) and configures JSON logging through [`logging.py`](../apps/api/reviewpulse_api/core/logging.py).
3. FastAPI registers `GET /health` with a Pydantic response model named `HealthResponse`.
4. The handler returns `HealthResponse(status="ok")`; FastAPI serializes it as `{"status":"ok"}` with HTTP 200.
5. Compose's API health check and CI's `curl` check call that route.

`get_settings()` is cached, avoiding repeated environment parsing during one process. Settings default to host-local DB and Redis URLs for development; Compose overrides them with container-network URLs. The JSON formatter emits timestamp, level, logger, event, and optional `tenant_id` and `job_id`. It only adds those contextual fields when a caller provides them. It does **not** sanitize arbitrary message text; future code must avoid logging secrets and reviews.

`/health` is a **process health check**: it proves that the HTTP application can answer. It does not connect to the database, inspect migration state, test Redis, or validate an upload. The hosted smoke job checks those other pieces separately.

The web route is simpler: [`page.tsx`](../apps/web/src/app/page.tsx) returns a static “ReviewPulse / Dashboard foundation” page inside the root [`layout.tsx`](../apps/web/src/app/layout.tsx). There is no API call or data visualization yet.

## 5. The database schema and its safety constraints

[`models/tables.py`](../apps/api/reviewpulse_api/models/tables.py) defines **14 tables** with SQLAlchemy. IDs are `bigint` identity values. Timestamp columns use timezone-aware SQL types and `created_at` defaults to the database's current time; the project convention is UTC. The table types are a contract, while the Alembic migrations create the actual database objects.

| Table | Why it exists | Phase 0 relationship or constraint |
|---|---|---|
| `tenants` | Organizations or accounts whose data must be separated | Global tenant identity. |
| `users` | Person identity supplied by a future auth system | `external_subject` is unique; auth is not integrated. |
| `memberships` | A user's role within a tenant | Unique tenant/user pair; role restricted to `admin`, `analyst`, or `viewer`. |
| `credentials` | Future store connection records | One row per tenant/store; encrypted blob column and allowed status values; encryption logic is not built. |
| `reviews` | Canonical review data for every source | Tenant, source, and external ID identify a review; rating is constrained to 1–5 when present. |
| `embeddings` | Future vector for a review and model version | Composite tenant/review foreign key; vector dimension is open until a model is selected. |
| `themes` | Future complaint theme and analysis window | Tenant ID, model version, optional time window. |
| `review_themes` | Evidence link between a review and theme | Composite tenant-scoped foreign keys and unique link; prevents a link between different tenants' rows. |
| `ingest_jobs` | Future upload/sync job status and counts | Counts default to zero; processing code comes in Phase 1. |
| `validation_runs` | Future measured model results | Tenant may be null for a platform-wide run; no results are populated. |
| `drift_alerts` | Future drift window and alert state | State restricted to `open`, `acknowledged`, or `resolved`. |
| `llm_usage` | Future provider, tokens, cost, purpose | Tracking columns exist; no LLM calls or budget enforcement. |
| `api_keys` | Future public API access | Hashed-key column exists; no API-key auth yet. |
| `audit_log` | Future security-sensitive action history | Actor, action, target, tenant fields; no events written yet. |

### How multi-tenancy is represented

Except `tenants` and `users`, every table has `tenant_id`. `validation_runs.tenant_id` is deliberately nullable so it can represent platform-wide evaluations; its current RLS policy does not make such rows visible to ordinary tenant connections. A membership lets one user belong to more than one tenant, with a role in each.

There are three different layers to distinguish:

1. **Schema identity:** most rows store a `tenant_id`; a review belongs to one tenant.
2. **Relationship consistency:** `embeddings` and `review_themes` use foreign keys containing both `tenant_id` and the referenced row ID. A link labeled tenant A cannot point to tenant B's review or theme. A unique constraint on `(tenant_id, id)` on referenced tables supports those composite keys.
3. **Access policy:** migration `0001` enables and forces RLS on `tenants` and tenant-owned tables. Its policy compares row tenant ID to `current_setting('app.tenant_id', true)` and applies the same condition when writing.

That policy is only a foundation. The current application has **no authenticated session, no code that sets transaction-local `app.tenant_id`, and no tenant-aware resource endpoints**. The Compose database user is the PostgreSQL user created by `POSTGRES_USER`, which has elevated privileges; a superuser can bypass RLS. Phase 9 must add a restricted runtime role, derive tenant ID from authenticated identity, set the DB context safely, and run a cross-tenant endpoint and RLS test matrix. Therefore, Phase 0 verifies that RLS is installed, **not** that runtime isolation is proven.

### How idempotent ingestion is prepared

Migration `0002` creates the unique index `uq_reviews_tenant_source_external` on `(tenant_id, source, external_review_id)`. Suppose tenant 7 receives Google Play review `g-42` twice. The database cannot store two rows with that same triple. Another tenant may store `g-42`, and the same tenant may store a different source's `g-42`, because those represent distinct identities. The index is a database backstop against duplicate identity.

The Phase 1 shared insert path must use `INSERT ... ON CONFLICT DO NOTHING` and derive a stable content hash for uploads without an external ID. Those behaviors are **not implemented** in Phase 0. The schema unit test checks the index definition; the hosted smoke job confirms that PostgreSQL actually has the index after migration. Neither check demonstrates a re-upload outcome yet.

### How traceability and privacy are prepared

`review_themes` will give each theme a path back to actual review IDs, with an optional relevance score. A theme label alone is insufficient evidence. Phase 0 defines that join; it does not generate themes or verify LLM citations. `reviews` has separate `raw_text` and `redacted_text` fields. That separation supports the rule that downstream features use redacted text, but redaction and raw-text retention are Phase 2. No review ingestion or privacy metric exists yet. Model quality is **TBD (run make eval)** once later phases implement evaluation.

## 6. Migrations: from Python definitions to PostgreSQL

The model file and migrations serve different jobs:

- [`models/tables.py`](../apps/api/reviewpulse_api/models/tables.py) declares the target structure that application code and schema tests inspect.
- [`alembic/env.py`](../apps/api/alembic/env.py) loads the database URL from Pydantic Settings and gives Alembic the SQLAlchemy metadata.
- [`0001_initial_schema.py`](../apps/api/alembic/versions/0001_initial_schema.py) enables the `vector` extension, creates the tables and their constraints, then adds tenant RLS policies.
- [`0002_review_identity_index.py`](../apps/api/alembic/versions/0002_review_identity_index.py) adds the review identity index without editing the already-written initial migration.
- [`alembic.ini`](../apps/api/alembic.ini) points Alembic at the script directory; [`script.py.mako`](../apps/api/alembic/script.py.mako) is its revision template.

When `alembic upgrade head` runs against an empty database, Alembic applies `0001`, then `0002`, and records the current revision in `alembic_version`. On a database already at head, it has nothing new to apply. A future schema change should be a **new revision**, not an edit to an already-applied one. This keeps development, CI, and deployment histories comparable.

An offline Alembic SQL rendering is useful for syntax review without PostgreSQL, but it cannot prove an extension installs or policies exist in a real DB. Hosted CI therefore applies the migrations against a PostgreSQL service, and the Compose smoke job applies them inside the running stack and queries the resulting objects.

## 7. How to run and verify Phase 0

### On the Windows PowerShell laptop: lightweight checks

Run these from `D:\Projects\ReviewDecoder` after installing the locked dependencies once. `make` and Docker are not required for this path. PowerShell can call `npm.cmd` when the `npm.ps1` shim is blocked by execution policy.

```powershell
cd D:\Projects\ReviewDecoder
uv sync --locked
npm.cmd ci --prefix apps/web
uv run --offline ruff check .
uv run --offline mypy
uv run --offline pytest
npm.cmd run lint --prefix apps/web
npm.cmd run typecheck --prefix apps/web
```

`uv sync --locked` and `npm.cmd ci` are **setup** steps and may need a network connection if their caches are empty. Subsequent `uv run --offline ...` commands do not fetch packages or ML models. The local tests use FastAPI's in-process `TestClient` and SQLAlchemy metadata; they do not need PostgreSQL, Redis, Docker, or an LLM key. `pytest` excludes the `eval` and `e2e` markers by default. The four Phase 0 tests check `/health`, tenant ID columns, tenant-consistent theme links, and uniqueness. A non-failing Starlette deprecation warning was seen during the health test.

The [`Makefile`](../Makefile) bundles the same quality checks as `make lint` and `make test` on systems with Make. It also defines `setup`, `up`, `down`, and `migrate`. Its `eval`, `load`, and `seed` targets currently print planned-work messages; running them does **not** produce benchmark files or seed data.

### Hosted stack smoke check: the verified route

The repository's [CI workflow](../.github/workflows/ci.yml) triggers on pushes and pull requests. Open [the successful Phase 0 run](https://github.com/Eternal-coder27/ReviewDecoder/actions/runs/38439784072) and inspect **both** jobs:

1. `lint-test-migrate` installs locked dependencies with caches, runs Ruff, mypy, web ESLint and TypeScript, runs offline pytest, and applies migrations to a fresh PostgreSQL service with pgvector.
2. `compose-smoke` validates the Compose file, builds the images, starts all six services with `--wait`, and confirms each container is running.
3. It runs Alembic inside the API container, checks revision `0002_review_identity_index`, queries PostgreSQL for the `vector` extension and unique review index, checks that `reviews` has RLS enabled and forced, requests `/health`, and requests `/` from the web app.
4. On failure it prints service state and logs; it always tears down the temporary stack and volume.

This hosted smoke test is the answer to the laptop constraint: no local `docker compose up` was run, and no ML model was downloaded locally. The result proves the Phase 0 stack starts and the migration applies in the tested CI environment. It does not benchmark throughput or exercise the future ingestion pipeline.

### If using a sufficiently capable Docker host later

These are the direct commands represented by the Makefile, given for understanding and for a future suitable host. **They are not needed on the low-spec laptop.**

```powershell
docker compose up --build -d --wait
docker compose exec -T api uv run --no-dev --offline alembic -c apps/api/alembic.ini upgrade head
docker compose exec -T api uv run --no-dev --offline alembic -c apps/api/alembic.ini current
Invoke-RestMethod http://localhost:8000/health
Invoke-WebRequest http://localhost:3000/
docker compose down
```

The expected health body is `{"status":"ok"}`. `alembic current` should show `0002_review_identity_index`. `docker compose down` leaves the named DB volume; `down --volumes` removes it and should be used only for intentionally disposable data, as in CI. Starting the containers and applying the migration are separate operations.

## 8. What each of the eight tasks delivered

The work was committed one Phase 0 checkbox at a time and pushed to `origin/main`; later commits recorded acceptance and added hosted smoke coverage.

| Order | Phase 0 checkbox | Main result | Commit |
|---|---|---|---|
| 1 | Monorepo layout | API package, ML package placeholders, minimal Next.js page, evaluation/docs/script directories | `1766898` |
| 2 | Compose stack | PostgreSQL/pgvector, Redis, API, worker, Beat, web definitions | `fbf8703` |
| 3 | FastAPI skeleton | `/health`, Pydantic Settings, JSON logging | `d522dd6` |
| 4 | Full models and initial migration | Fourteen SQLAlchemy tables, migration `0001`, tenant relationships, RLS DDL | `6d13d89` |
| 5 | Review identity index | Migration `0002` and model index for `(tenant_id, source, external_review_id)` | `408ceba` |
| 6 | Quality tooling | `pyproject.toml`, Python/Node lockfiles, Make targets, Ruff, mypy, pytest, ESLint, TypeScript, pre-commit | `60d11e5` |
| 7 | GitHub Actions | Push/PR lint, tests, dependency caches, and a live migration check | `162c70f` |
| 8 | ADR | The normalized-schema decision and honest security caveats | `4704262` |

The Phase 0 status entry followed in `1a942ae`. The hosted Compose smoke job was added in `ed80306`, and the verified acceptance was recorded in `12af34d`. The eight checkboxes remain checked in [`TASKS.md`](../TASKS.md); all Phase 1 checkboxes remain empty.

## 9. Folder and file map

Read this section as a map from **responsibility to location**. An empty package or placeholder directory reserves a future component; it does not mean that feature is running.

| Path | What it does now |
|---|---|
| [`AGENTS.md`](../AGENTS.md) | Project rules, architecture promises, stack, testing and security standards. |
| [`TASKS.md`](../TASKS.md) | Ordered phases, acceptance criteria, checked work and status log. |
| [`Makefile`](../Makefile) | Named setup, service, migration and quality commands; later-phase commands are honest placeholders. |
| [`docker-compose.yml`](../docker-compose.yml) | Six services, ports, environment wiring, dependencies, health checks, database volume. |
| [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) | Hosted lint/test/migration job and six-service smoke job. |
| [`pyproject.toml`](../pyproject.toml) | Python dependencies and Ruff, mypy, pytest configuration, including test markers. |
| [`uv.lock`](../uv.lock) | Exact resolved Python dependency graph for `uv sync --locked`. |
| [`.pre-commit-config.yaml`](../.pre-commit-config.yaml) | Local Ruff and mypy hooks; installing hooks is optional setup. |
| [`.env.example`](../.env.example) | Sample local DB, Redis and log-level settings; real `.env` is ignored. |
| [`.gitignore`](../.gitignore) | Excludes environments, caches, Node build output, secrets, and raw `eval/data` files. |
| [`.dockerignore`](../.dockerignore) and [`apps/web/.dockerignore`](../apps/web/.dockerignore) | Keep irrelevant local files out of image build contexts. |
| [`apps/api/Dockerfile`](../apps/api/Dockerfile) | Shared Python image for API, worker and Beat, installed from the lockfile. |
| [`apps/api/reviewpulse_api/__init__.py`](../apps/api/reviewpulse_api/__init__.py) | Marks the API import package. |
| [`apps/api/reviewpulse_api/main.py`](../apps/api/reviewpulse_api/main.py) | FastAPI creation and `/health`. |
| [`apps/api/reviewpulse_api/core/config.py`](../apps/api/reviewpulse_api/core/config.py) | Typed settings from environment and `.env`. |
| [`apps/api/reviewpulse_api/core/logging.py`](../apps/api/reviewpulse_api/core/logging.py) | JSON log formatter and root logging configuration. |
| [`apps/api/reviewpulse_api/core/__init__.py`](../apps/api/reviewpulse_api/core/__init__.py) | Marks the core package. |
| [`apps/api/reviewpulse_api/models/tables.py`](../apps/api/reviewpulse_api/models/tables.py) | ORM classes, columns, foreign keys, checks, and review index definition. |
| [`apps/api/reviewpulse_api/models/__init__.py`](../apps/api/reviewpulse_api/models/__init__.py) | Exposes `Base` metadata to Alembic and tests. |
| [`apps/api/reviewpulse_api/workers/celery_app.py`](../apps/api/reviewpulse_api/workers/celery_app.py) | Celery app configured with the Redis broker. |
| [`apps/api/reviewpulse_api/workers/__init__.py`](../apps/api/reviewpulse_api/workers/__init__.py) | Marks the worker package. |
| [`apps/api/reviewpulse_api/routers/__init__.py`](../apps/api/reviewpulse_api/routers/__init__.py) | Placeholder package for versioned feature routes. |
| [`apps/api/reviewpulse_api/schemas/__init__.py`](../apps/api/reviewpulse_api/schemas/__init__.py) | Placeholder package for request/response models. |
| [`apps/api/reviewpulse_api/services/__init__.py`](../apps/api/reviewpulse_api/services/__init__.py) | Placeholder package for business operations. |
| [`apps/api/alembic.ini`](../apps/api/alembic.ini) | Alembic configuration and Python import paths. |
| [`apps/api/alembic/env.py`](../apps/api/alembic/env.py) | Alembic entry point for online/offline migration modes. |
| [`apps/api/alembic/script.py.mako`](../apps/api/alembic/script.py.mako) | Template for future migration files. |
| [`apps/api/alembic/versions/0001_initial_schema.py`](../apps/api/alembic/versions/0001_initial_schema.py) | Initial tables, vector extension, RLS policies. |
| [`apps/api/alembic/versions/0002_review_identity_index.py`](../apps/api/alembic/versions/0002_review_identity_index.py) | Unique review identity index. |
| [`apps/api/tests/test_health.py`](../apps/api/tests/test_health.py) | Offline HTTP test through FastAPI TestClient. |
| [`apps/api/tests/test_schema.py`](../apps/api/tests/test_schema.py) | Offline metadata checks for table count, tenant columns, composite links, and uniqueness. |
| [`apps/web/Dockerfile`](../apps/web/Dockerfile) | Installs, builds, and serves the Next.js app in a container. |
| [`apps/web/package.json`](../apps/web/package.json) and [`apps/web/package-lock.json`](../apps/web/package-lock.json) | Exact web dependencies and lint, typecheck, build, start scripts. |
| [`apps/web/eslint.config.mjs`](../apps/web/eslint.config.mjs) | ESLint flat configuration for Next and TypeScript. |
| [`apps/web/tsconfig.json`](../apps/web/tsconfig.json) | Strict TypeScript compiler settings. |
| [`apps/web/next-env.d.ts`](../apps/web/next-env.d.ts) | Next.js-generated TypeScript type references. |
| [`apps/web/src/app/layout.tsx`](../apps/web/src/app/layout.tsx) | Root HTML layout and page title. |
| [`apps/web/src/app/page.tsx`](../apps/web/src/app/page.tsx) | Static foundation landing page. |
| [`packages/ml/reviewpulse_ml/__init__.py`](../packages/ml/reviewpulse_ml/__init__.py) | Shared ML import package placeholder. |
| `packages/ml/reviewpulse_ml/{redaction,sentiment,themes,drift,eval}/__init__.py` | Separate future processing/evaluation packages. No classifier or model download exists. |
| [`eval/data/.gitkeep`](../eval/data/.gitkeep) | Preserves the raw-data directory while `.gitignore` excludes future local datasets. |
| [`docs/adr/001-normalized-schema.md`](adr/001-normalized-schema.md) | Records the canonical schema, bigint IDs, tenant relationships, and deferred safeguards. |
| `apps/api/alembic/.gitkeep`, `apps/api/tests/.gitkeep`, `docs/adr/.gitkeep`, `eval/{labels,load,results}/.gitkeep`, `packages/ml/tests/.gitkeep`, `scripts/.gitkeep` | Preserve otherwise empty directories in Git so each later phase has its intended location. |
| `eval/labels/`, `eval/results/`, `eval/load/`, `packages/ml/tests/`, `scripts/` | Planned locations from `AGENTS.md`; currently these contain only marker files, with no labels, results, ML tests, or scripts. |

There is no implemented `packages/ml/reviewpulse_ml/interfaces.py` yet: `NormalizedReview`, `ReviewSource`, and fakes are the first Phase 1 task. Likewise there is no `docs/architecture.md` yet; that is scheduled for later documentation work. This guide is a Phase 0 learning document, not a claim that those later deliverables exist.

## 10. Problems encountered and fixes

These are the significant observed setup, code, and verification problems from the Phase 0 work. They explain *why* the current commands and versions look the way they do.

| What happened | Cause or diagnosis | How it was handled / lesson |
|---|---|---|
| `make` and Docker were unavailable on the Windows laptop. | The local machine did not have those executables, and the owner set a low-spec constraint. | Created the required Makefile and Compose definition, used direct `uv run` and `npm.cmd` for lightweight local checks, and ran the stack in GitHub Actions instead. No local Compose run or ML model download was attempted. |
| The first shell's `python` was MSYS2 Python 3.12 without `pip`, whereas a separate Python 3.11 installation was available. | PowerShell PATH resolved different Python installations in different contexts. | Selected the Python 3.11 installation, installed `uv` there, resolved the lockfile, and ran the project tools through `uv`. Verify interpreter paths when packaging behavior is surprising. |
| PowerShell blocked the `npm.ps1` shim. | Local script execution policy blocked the shim, not npm itself. | Used `npm.cmd`, the Windows command executable, for install, lint, and typecheck. |
| An early file patch attempted to delete and add the same model path in one operation. | The patch operation rejected that combination. | Reapplied the change as an update/add patch. This was a tooling edit issue, not a code failure. |
| Ruff flagged import order and long lines in model/migration files. | The source did not yet satisfy the configured `I` and `E` rules. | Applied Ruff's safe import fix and edited the remaining lines; reran Ruff and mypy. The quality gate is meant to catch this before a task is checked off. |
| A health test emitted a `StarletteDeprecationWarning`. | A dependency used by the in-process test client emitted a deprecation warning. | Confirmed it was non-failing; the test still returned the expected 200 and JSON. Do not confuse a warning with a failed check. |
| Early Next.js dependency choices showed npm audit advisories; a first upgrade still left transitive production advisories. | Vulnerabilities were in the resolved dependency tree, including transitive packages. | Updated Next and `eslint-config-next` to 16.4.0 and refreshed the lockfile; the production `npm audit --omit=dev` check then reported zero vulnerabilities in that checked graph. That is a point-in-time dependency check, not a permanent security guarantee. |
| `npm install` stalled on a package tarball, and `npm ci --offline` initially returned `ENOTCACHED`. | The lockfile could be available while the required tarball was absent from the local cache. | Populated the missing cache entry, retried the locked install, then completed the version update. A lockfile does not make a cold machine's install network-free. |
| The first Next 16 ESLint configuration failed with a circular JSON/config error. | The old compatibility-wrapper pattern did not work with the selected flat-config packages. | Switched to direct `eslint-config-next/core-web-vitals` and `/typescript` flat imports; ESLint passed. |
| `git add .` initially failed creating `.git/index.lock`. | The sandbox prevented that repository metadata write. | Retried with the approved repository write permission, then kept the checkbox-by-checkbox commit and push sequence. |
| One `git push origin main` failed with a remote `commit_refs` error. | A transient remote push failure; source changes were already committed locally. | Retried the push and confirmed the branch reached the remote. |
| Local migration verification could only render SQL, not prove a real PostgreSQL apply. | Docker was absent locally. | Added CI PostgreSQL migration coverage and a separate hosted Compose smoke job. The final successful run verifies fresh migration, pgvector, index, RLS flags, and HTTP endpoints. |
| A GitHub connector and an in-app Actions view returned 404 for the private repository. | Those access paths did not expose the run in the available session. | Used an authorized read-only GitHub API check with existing Git credentials in memory to confirm run status; no token was printed or stored in the repo. |

The key debugging method was to separate **environment failure** (missing command or cache), **source failure** (Ruff/ESLint), and **system verification gap** (no local database). Each needed a different fix. None justified marking Phase 0 accepted solely because a source file existed.

## 11. What the checks prove and what remains planned

| Check or claim | Evidence now | Limit |
|---|---|---|
| Python and web quality gates pass | Local `uv run --offline` checks and hosted `lint-test-migrate` job | These are static checks and four foundation tests, not feature tests. |
| The API answers `/health` | Offline TestClient and hosted HTTP request | Handler does not query dependencies. |
| Six services start together | Hosted `compose-smoke` job | Starting a worker does not mean it processes reviews. |
| Empty PostgreSQL can reach migration head | Both CI jobs apply Alembic; smoke checks `0002` | Future migrations still need their own checks. |
| `vector`, review unique index, and review RLS flags exist | Hosted SQL queries in smoke job | RLS behavior with authenticated tenants and a restricted role is not tested. |
| One schema can support multiple review sources | Models, migration, and ADR | Source adapters and upload endpoint are Phase 1. |
| Re-uploading creates no duplicates | **Not yet proven** | Unique index is present; insert behavior and re-upload test are Phase 1. |
| Review text is redacted and purged | **Not yet built** | Phase 2 must implement and measure it. |
| Sentiment/themes/drift are measured | **TBD (run make eval)** | No model results or evaluation files yet. |
| Load throughput and p95 | **Not measured** | Load scripts and result file are later work. |

This is the precise meaning of “Phase 0 complete”: its own acceptance gate passed, including a real hosted stack and migration. It is not the whole project's definition of done.

## 12. Interview explanation and cross questions

### A short explanation you can rehearse

> “I built the foundations for ReviewPulse, a multi-tenant app-review analysis platform. Phase 0 is a Python FastAPI service, a minimal Next.js web app, PostgreSQL with pgvector, and Redis-backed Celery worker and scheduler, orchestrated by Docker Compose. I defined one normalized SQLAlchemy review schema and versioned it with Alembic, including tenant-scoped relationships, a unique review identity index, and initial row-level security policies. I added locked dependencies, linting, type checks, offline unit tests, and GitHub Actions. Because my laptop is low-spec and has no Docker, CI builds and smoke-tests all six services and applies migrations on a real PostgreSQL instance. The ingestion and ML workflow is intentionally later work.”

### Questions an interviewer might ask

**1. Why one `reviews` table for all sources?**  Every adapter can normalize its input into a shared shape. Redaction, sentiment, themes, and reporting can then use one contract and one evidence trail. The trade-off is that source-specific fields require careful normalization or a separate extension rather than leaking source logic throughout the pipeline.

**2. What makes ingestion idempotent?**  Today, the unique `(tenant_id, source, external_review_id)` index stops duplicate identities in PostgreSQL. The complete behavior requires Phase 1's shared `ON CONFLICT DO NOTHING` insert, stable hashes for uploads without source IDs, and tests with repeated uploads and overlapping workers. I would not claim re-upload idempotency before those tests.

**3. Is tenant isolation complete because RLS exists?**  No. Phase 0 creates tenant columns, composite foreign keys, and RLS policy DDL. The runtime must still authenticate a user, derive tenant ID from the session, use a restricted database role, set `app.tenant_id` per transaction, and prove cross-tenant reads/writes fail. The current Compose database account has elevated privileges, so the smoke test only checks that RLS is configured.

**4. Why include `tenant_id` in `review_themes` when review and theme already have IDs?**  A composite foreign key `(tenant_id, review_id)` plus `(tenant_id, theme_id)` prevents a link row labeled tenant A from pointing to tenant B's review or theme. It keeps evidence links tenant-consistent at the database layer.

**5. Why use Alembic instead of `Base.metadata.create_all()`?**  A migration is an ordered, reviewable history of database changes. `create_all()` can create missing tables but does not manage evolution or record which revision a database has. Alembic also includes explicit extension and RLS DDL here.

**6. What exactly does `/health` prove?**  It proves FastAPI/Uvicorn can answer an HTTP request and serialize the expected JSON. It does not prove DB availability, Redis connectivity, migrations, authentication, or business workflow. The hosted smoke test performs separate DB/object checks.

**7. Why Redis and Celery if they do no work yet?**  Review upload and sync will take longer than an HTTP request. A queue lets the API return a job ID while a worker processes batches; Beat will schedule polling. Phase 0 verifies the processes and broker configuration can start. Job semantics arrive in Phase 1 and later.

**8. What does pgvector contribute now?**  The migration installs the extension and creates a vector column for future review embeddings. No vectors are generated or searched yet. Its dimension stays unspecified until an embedding model is chosen and validated.

**9. How is the project tested without Docker on your laptop?**  The fast local gate uses `uv run --offline` for Ruff, mypy, pytest and `npm.cmd` for web lint/typecheck. The tests use an in-process HTTP client and ORM metadata, so they need no external service. GitHub Actions supplies the separate real PostgreSQL and six-container smoke evidence.

**10. What does “offline testable” mean here?**  Test execution needs no network, live store, model download, or API key once dependencies are installed. A fresh dependency install can still require a network or a populated cache. Real-model evaluation is deliberately separate.

**11. How do you protect raw review data?**  Phase 0 only separates `raw_text` and `redacted_text` in the schema and avoids logging reviews in existing code. The actual first-step redaction, retention purge, and leakage tests are Phase 2. I would explain the planned control, not claim it is already enforced.

**12. What would you show as proof of Phase 0?**  The successful [GitHub Actions run](https://github.com/Eternal-coder27/ReviewDecoder/actions/runs/38439784072), its two jobs, the migration revision and SQL smoke queries, the four offline tests, the Compose file, and the ADR. I would identify exactly which claims each proves and their limits.

## 13. A practical learning route

1. **Read the contracts:** [`AGENTS.md`](../AGENTS.md), the eight Phase 0 boxes in [`TASKS.md`](../TASKS.md), and [`ADR 001`](adr/001-normalized-schema.md). Be able to say which features are only designed.
2. **Trace an HTTP request:** read [`main.py`](../apps/api/reviewpulse_api/main.py), [`config.py`](../apps/api/reviewpulse_api/core/config.py), and [`test_health.py`](../apps/api/tests/test_health.py). Predict the `/health` response before running pytest.
3. **Trace service startup:** read [`docker-compose.yml`](../docker-compose.yml), then both Dockerfiles. Identify which service waits for which health check and why `db` is a hostname only inside Compose.
4. **Trace schema to migration:** choose `reviews` or `review_themes` in [`tables.py`](../apps/api/reviewpulse_api/models/tables.py), find the matching DDL in [`0001`](../apps/api/alembic/versions/0001_initial_schema.py), then find the review identity change in [`0002`](../apps/api/alembic/versions/0002_review_identity_index.py).
5. **Run the laptop gate:** execute the offline Ruff, mypy, pytest, ESLint, and TypeScript commands from [section 7](#7-how-to-run-and-verify-phase-0). Explain what each tool catches.
6. **Read the hosted smoke job:** compare the CI commands with the green run. For each assertion, state what it proves and what it cannot prove.
7. **Rehearse aloud:** explain the short architecture story, then answer questions 2, 3, 5, and 6 without reading. Those are common cross questions about idempotency, isolation, migrations, and health.

**Ready-for-Phase-1 check:** You can sketch the six services, trace `/health`, describe how a model maps to a migration, explain the three tenancy layers and the index, and separate verified Phase 0 behavior from later pipeline work. Phase 1 remains untouched until the owner chooses to start it.
