# AGENTS.md: ReviewPulse

You are the lead engineer on **ReviewPulse**, a portfolio-grade, multi-tenant platform that turns app-store reviews into trustworthy insight. Read this file fully before every task. The phased work plan is in `TASKS.md`. Work through it in order.

## 1. Mission

ReviewPulse ingests app reviews (live from Google Play and App Store Connect, or from CSV/JSON upload), redacts personal data, scores sentiment with a model we have measured, clusters reviews into complaint themes that link to the real reviews behind them, detects drift after releases, and presents everything in a dashboard with reports, alerts and a public API.

Positioning: this is a **trust layer**, not an AI summarizer. Three promises must hold everywhere in the code:

1. **Measured.** Every quality claim comes from a script and a committed results file.
2. **Traceable.** Every theme links to real review IDs; every LLM citation is verified.
3. **Private.** Raw personal data never reaches long-term storage or a third-party model.

The owner will put this on a resume and demo it live. Build it so every claim survives an interview.

## 2. Non-negotiable principles

1. **One normalized schema.** All sources (upload, Google Play, Apple) are adapters that write the same `reviews` shape. Nothing downstream may know or care about the source.
2. **Never invent metrics.** Do not hardcode accuracy, F1, latency, recall, or any number in code, README or docs. Numbers come only from files in `eval/results/` produced by `make eval` (or load tests in `eval/load/`). If a result does not exist yet, write `TBD (run make eval)`.
3. **Tenant isolation everywhere.** Every tenant-owned table has `tenant_id`. `tenant_id` comes from the authenticated session, **never** from a request parameter or body. Add Postgres row-level security as a second layer.
4. **Redact before anything else.** Text is redacted immediately after ingest. Only `redacted_text` may be sent to an LLM, embedded, clustered, displayed or exported. `raw_text` exists only until the retention purge.
5. **Secrets never touch the repo, logs, API responses or error messages.** Store store-credentials with envelope encryption (AES-GCM; key from env or secrets manager).
6. **Idempotent ingestion.** Unique index on `(tenant_id, source, external_review_id)`, inserts use `ON CONFLICT DO NOTHING`. Uploads without external IDs use a content hash.
7. **Offline-testable.** Unit and integration tests must pass with no network and no model downloads. Use fakes and recorded fixtures. Real-model evaluation is a separate marker (`eval`).
8. **Be honest in docs.** Unfinished things are described as "designed" or "planned", never as built.

## 3. Target repository layout

```
reviewpulse/
  AGENTS.md
  TASKS.md
  Makefile
  docker-compose.yml
  .github/workflows/ci.yml
  apps/
    api/                # FastAPI app
      reviewpulse_api/
        main.py
        core/           # config, security, db session, tenancy, logging
        models/         # SQLAlchemy models
        schemas/        # Pydantic schemas
        routers/        # /api/v1/*
        services/       # business logic
        workers/        # Celery app + tasks (ingest, nlp, sync, drift)
      alembic/
      tests/
    web/                # Next.js (App Router, TypeScript)
  packages/
    ml/
      reviewpulse_ml/
        interfaces.py   # Protocols (see section 6)
        redaction/
        sentiment/      # vader, hf_pretrained, finetuned, llm
        themes/         # embeddings, bertopic, naming, verification
        drift/
        eval/
      tests/
  eval/
    data/               # gitignored raw data; small samples allowed
    labels/             # hand-labeled holdout (CSV, committed)
    results/            # generated JSON/MD metrics (committed)
    load/               # load-test scripts and results
  docs/
    adr/                # architecture decision records
    architecture.md
  scripts/              # dataset loaders, labeling-sample generator
```

## 4. Tech stack (pin versions in lockfiles)

| Layer | Choice |
|---|---|
| API | Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic |
| Jobs | Celery, Redis, Celery Beat |
| DB | PostgreSQL + pgvector |
| ML | Presidio, Hugging Face Transformers, sentence-transformers, BERTopic, scikit-learn |
| LLM | Provider-agnostic `LLMClient` interface (section 6) |
| Web | Next.js (App Router), TypeScript strict, Tailwind, Recharts, typed client generated from OpenAPI |
| Auth | Pluggable (Clerk, Supabase Auth, or Auth.js). Ask the owner which before implementing Phase 9. |
| Quality | pytest, ruff, mypy, pre-commit, pip-audit, Dependabot |
| Infra | Docker (multi-stage), GitHub Actions, Vercel (web), Railway/Render/Fly (api, workers, db, redis) |
| Observability | Sentry, structured JSON logs, k6 or Locust |

Use `uv` for Python dependency management unless the repo already uses something else. Keep dependencies minimal and justified.

## 5. Data model (summary)

| Table | Notes |
|---|---|
| `tenants`, `users`, `memberships` | Roles: `admin`, `analyst`, `viewer` |
| `credentials` | `tenant_id`, `store`, `encrypted_blob`, `status` (`active`, `needs_reconnect`), timestamps |
| `reviews` | `id`, `tenant_id`, `source`, `external_review_id`, `rating`, `raw_text` (nullable after purge), `redacted_text`, `language`, `review_date`, `app_version`, `sentiment_label`, `sentiment_score`, `is_uncertain`, `model_version`, `created_at` |
| `embeddings` | `review_id`, `vector` (pgvector), `model_version` |
| `themes` | `id`, `tenant_id`, `label`, `summary`, `model_version`, window fields |
| `review_themes` | `review_id`, `theme_id`, `relevance_score` (this join table makes themes traceable) |
| `ingest_jobs` | `tenant_id`, `source`, `status`, counts (received, inserted, duplicates, rejected), errors |
| `validation_runs` | `tenant_id` nullable, `model_version`, accuracy, macro_f1, per-class metrics, confusion_matrix (json), `created_at` |
| `drift_alerts` | window start/end, metric, value, threshold, `state` (`open`, `acknowledged`, `resolved`) |
| `llm_usage` | `tenant_id`, provider, model, tokens in/out, cost, purpose, `created_at` |
| `api_keys` | hashed key, `tenant_id`, scopes, `last_used_at` |
| `audit_log` | actor, action, target, `created_at` |

Rules: UUID or bigint PKs (choose one, stay consistent). All timestamps are UTC. Never edit an already-applied Alembic migration; add a new one.

## 6. Core interfaces (implement exactly; extend, do not bypass)

```python
# packages/ml/reviewpulse_ml/interfaces.py
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Protocol, Sequence
from pydantic import BaseModel

@dataclass(frozen=True)
class NormalizedReview:
    source: str                       # 'upload' | 'google_play' | 'app_store'
    external_review_id: str
    raw_text: str
    rating: int | None = None
    review_date: datetime | None = None
    app_version: str | None = None
    language: str | None = None

class ReviewSource(Protocol):
    """Adapter. Upload, Google Play and Apple all implement this."""
    def fetch(self, since: datetime | None = None) -> Iterable[NormalizedReview]: ...

@dataclass(frozen=True)
class SentimentResult:
    label: str                        # 'positive' | 'neutral' | 'negative'
    score: float                      # confidence 0..1
    is_uncertain: bool
    model_version: str

class SentimentClassifier(Protocol):
    name: str
    version: str
    def predict(self, texts: Sequence[str]) -> list[SentimentResult]: ...

class Redactor(Protocol):
    def redact(self, text: str) -> str: ...

class LLMClient(Protocol):
    def complete_json(self, *, system: str, user: str, schema: type[BaseModel],
                      tenant_id: int, purpose: str) -> BaseModel:
        """Must: validate output against schema, retry at most 2x on invalid JSON,
        record tokens and cost in llm_usage, enforce the tenant budget cap."""
```

Ship a `FakeSentimentClassifier`, `FakeRedactor`, and `FakeLLMClient` for tests.

## 7. Commands (create these Makefile targets and keep them working)

| Command | Purpose |
|---|---|
| `make setup` | Install Python and web dependencies |
| `make up` / `make down` | docker compose: Postgres (pgvector), Redis, api, worker, beat, web |
| `make migrate` | Run Alembic migrations |
| `make test` | Unit + integration tests, offline |
| `make lint` | ruff, mypy, web lint and typecheck |
| `make eval` | Score models on `eval/labels/`, write `eval/results/*.json` (needs models; may download) |
| `make load` | Run the load test and write `eval/load/results.json` |
| `make seed` | Load the sample dataset into a demo tenant |

Before declaring any task done: `make lint` and `make test` must pass.

## 8. Coding conventions

- Python: type hints everywhere, `ruff` clean, `mypy` clean on `reviewpulse_*` packages. Small functions, no global mutable state, config via Pydantic Settings and environment variables.
- API: versioned under `/api/v1`, Pydantic request/response models, cursor pagination, consistent error body `{ "error": { "code", "message" } }`, OpenAPI kept accurate (the web client is generated from it).
- Celery tasks: idempotent, retried with backoff, never take raw text in task arguments for long (pass IDs, load from DB).
- Logging: structured JSON, include `tenant_id` and `job_id`, never log review text, credentials or tokens.
- Frontend: TypeScript strict, no `any`, loading/empty/error states for every data view, responsive, keyboard accessible.
- Commits: small, imperative messages. One phase task per PR/branch when possible.
- Architecture decisions: add a short ADR in `docs/adr/NNN-title.md` for any non-obvious choice (what, why, alternatives).

## 9. Testing requirements

Markers: `unit`, `integration`, `eval` (slow, needs models), `e2e`.

Must exist by the end of the project:

- Redaction: planted-PII leakage test plus precision/recall on a synthetic set
- Ingestion: re-upload creates zero duplicates; overlapping pollers create zero duplicates
- Sync adapters: mocked tests using recorded Google Play and Apple responses (store fixtures in `apps/api/tests/fixtures/`)
- Theme naming: a test proving an LLM citation of a review ID outside the cluster is rejected and logged
- Evaluation gate: CI fails when macro-F1 on the golden set drops below the configured threshold
- Golden-file regression for pipeline output on a fixed sample
- Drift: unchanged windows stay quiet; injected shifts of known size fire (record rates in `eval/results/drift.json`)
- Tenant isolation: an automated matrix calls every endpoint as tenant A against tenant B's resources and expects 403/404 every time
- Load test: 10,000-review upload, record throughput and p95

## 10. How to work (agent workflow)

1. Read `AGENTS.md` and `TASKS.md`. Find the first unchecked task in the lowest-numbered incomplete phase.
2. Restate the task and its acceptance criteria in 2-4 lines before coding.
3. Implement in small steps. Add or update tests with the code, not afterwards.
4. Run `make lint` and `make test`. Fix everything. Do not skip, delete or weaken tests to get green.
5. Tick the task in `TASKS.md`, add a line to the **Status log** at the bottom of `TASKS.md` (date, what changed, what is next), and summarize the change.
6. **Stop and ask the owner** instead of guessing when you need: API keys or accounts, a choice between auth providers or hosts, hand-labeled data, a paid resource, or a decision that changes the schema or security model. List exactly what you need and why.
7. Do not start the next phase until the current phase's acceptance criteria are met and verified by running the commands, not by reading the code.
8. If a requirement here conflicts with reality (an API behaves differently, a library is missing), do the safest thing, document it in an ADR, and flag it in your summary.

## 11. Things only the human can do (do not fake these)

- Create accounts and keys: LLM provider, Google Play Console, Apple Developer, Vercel, Railway/Render/Fly, Sentry
- Hand-label the 300-review holdout (agent generates the labeling sheet; owner fills it in; 100 are double-labeled)
- Run GPU fine-tuning in Colab or Kaggle (agent writes the notebook/script and instructions)
- Approve deployments and domain/DNS decisions
- Real-world live-sync testing against an app the owner controls

When blocked on one of these, continue with everything that is not blocked (mocks, fixtures, interfaces) and note the dependency in the Status log.

## 12. Security and privacy checklist (apply to every PR)

- [ ] No secret, token, or review text in logs or error messages
- [ ] New endpoints derive `tenant_id` from the session and enforce roles
- [ ] New tables carry `tenant_id` and have RLS policies
- [ ] Only `redacted_text` reaches embeddings, LLMs, exports and the UI
- [ ] Inputs validated (size limits on uploads, schema checks, rate limits)
- [ ] Dependencies pinned and scanned (`pip-audit`, npm audit)

## 13. Out of scope (do not build unless the owner asks)

Multi-language support, competitor benchmarking, billing/payments, mobile app, real-time websockets. Mention them only as "future work" in docs.

## 14. Definition of done for the whole project

- Upload and live Google Play sync feed the same pipeline (Apple sync is stretch)
- Model bake-off table generated from `make eval` and committed
- CI fails if model quality drops
- Every theme traces to verbatims; every LLM citation is verified
- PII leakage test passes; redaction recall is published
- Drift alerts fire correctly; false-alarm and detection rates are measured
- Tenant isolation test passes on every endpoint
- Public deployment with monitoring, backups and load-test results
- README with demo GIF, architecture diagram and results; ADRs; API docs
