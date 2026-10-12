# ADR 001: One normalized review schema

Date: 2026-10-12

Status: Accepted for Phase 0

## Context

ReviewPulse will accept uploads and store syncs. Sentiment, redaction, themes, drift,
and reports must operate on the same review shape, and evidence must lead back to a
stored review. Tenant data must remain isolated even when later service code makes
a filtering mistake.

## Decision

- Every source writes to `reviews` with a `source` and `external_review_id`. The
  source adapters will normalize their input before persistence. The unique index
  on `(tenant_id, source, external_review_id)` is the database backstop for
  idempotent ingestion; the shared insert path and content hashes are Phase 1 work.
- All primary keys use bigint identities. `tenant_id` is required on tenant-owned
  tables. `validation_runs.tenant_id` may be null for platform-wide evaluations.
- Embeddings and review-to-theme links carry `tenant_id` as well as the referenced
  IDs. Composite foreign keys prevent those links from joining rows of different
  tenants. `review_themes` is the evidence trail for each theme.
- Review text has a temporary `raw_text` column and a separate `redacted_text`
  column. Redaction and retention behavior are Phase 2 work; no downstream
  feature may use `raw_text`.
- The initial migration enables and forces PostgreSQL row-level security on
  tenant-scoped tables. Its policy checks a transaction-local `app.tenant_id`
  setting. Session-derived tenant context, a restricted runtime database role,
  and isolation tests are Phase 9 work. Until then, the application must not
  claim verified runtime tenant isolation. Rows with a null tenant ID in
  `validation_runs` are visible only to migration or administrative connections
  under the current policy.
- The embedding vector has no fixed dimension in the first migration, because
  the production embedding model has not been chosen or measured. Later code
  must validate vector dimensions for each model version.

## Alternatives considered

- Separate review tables for uploads and each store would simplify adapters but
  duplicate downstream queries and weaken the single evidence path.
- Application filters alone would be simpler, but a missed filter could expose
  another tenant's records. RLS provides a second boundary when configured with
  a non-superuser runtime role.
- UUID keys would support distributed ID generation. Bigint identities keep
  foreign keys and the prescribed `LLMClient` tenant ID type consistent here.

## Consequences

All later ingestion paths must use the normalized review contract and perform
conflict-safe inserts. Theme and embedding writes must include matching tenant IDs.
The database migration can be checked offline as SQL; applying it and proving RLS
behavior requires a PostgreSQL instance and is covered by CI and later isolation
tests. Changing these choices requires a new migration and ADR.
