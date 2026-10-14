# ADR 002: Phase 1 development-only ingestion boundary

Date: 2026-10-14

Status: Accepted for Phase 1 development and CI; replace with authenticated sessions in Phase 9

## Context

Phase 1 needs a tenant-scoped upload API, while the owner chose to defer a real
authentication provider to Phase 9. Review text may contain personal data, and
the complete Presidio redaction and retention pipeline is scheduled for Phase 2.
The low-spec Windows laptop cannot run the six-service stack locally.

## Decision

- Upload and job-status routes require a bearer token configured through
  `INGEST_DEV_TOKEN`, with `INGEST_DEV_MODE=true`. The token maps to exactly one
  `INGEST_DEV_TENANT_ID` set in the environment. All three settings must be
  present and valid; the feature is disabled by default. The request cannot
  choose a tenant. This is a temporary development session, not user auth.
- Phase 1 CI generates an ephemeral token, seeds a synthetic tenant, and tests
  uploads containing only synthetic reviews. No token is committed or printed.
- The API bounds and parses the request, records safe per-row validation errors,
  stages the payload in Redis with a short TTL, and sends only job and tenant IDs
  to Celery. The worker inserts review batches and job counts in one database
  transaction. The unique review index handles overlapping deliveries.
- Do not upload real or personal review text into this Phase 1 development path.
  The worker stores `raw_text` for later processing, while automatic redaction
  and retention are not implemented yet. Before any real dataset is ingested or
  the route is enabled outside synthetic development/CI, Phase 2 must add and
  verify first-step redaction and raw-text purging.
- Phase 9 must replace the development token with the chosen authentication
  provider, a restricted database role, and tenant-isolation tests. RLS context
  is set per transaction now, but the Phase 0 Compose DB account has elevated
  privileges and does not prove enforcement.

## Alternatives considered

- Leave the endpoint unusable until Phase 9. This protects production but
  prevents the Phase 1 HTTP and worker acceptance test. The owner chose the
  development-only token for this phase.
- Accept a `tenant_id` header or body field. This violates the tenant-source
  rule and would allow callers to select another tenant.
- Put raw upload bytes into Celery arguments. This would retain sensitive text
  in broker messages and task logs longer than necessary.

## Consequences

The hosted smoke test can demonstrate 12,000-row upload, repeat-upload
deduplication, bad-row reporting, and overlapping jobs without local Docker or
real data. The development endpoint remains unsuitable for production use until
the privacy and authentication work is complete. Its behavior and limitations
must be explained honestly in demos and status reports.
