# Limitations

This repository is a credible engineering demonstration, not a claim of full production readiness.

## Demo data and integrations

- The public demo uses seeded sample records in a non-production workspace. Owners can clear generated activity and restore the six seeded leads and three mock integrations from Settings → Demo data, or via `POST /api/v1/organizations/demo/reset` with `{"confirm": true}`.
- `INTEGRATION_MODE=mock` is the default path and performs no external calls.
- Live HubSpot, Gmail, and Google Sheets adapters are implemented, including OAuth URL generation, token exchange, refresh helpers, idempotency checks, and verification reads.
- Live adapters are covered with fake HTTP tests only. No real provider account, OAuth grant, or external write was available during development.
- Mock integrations must not be represented as live integrations.

## LLM behavior

- `AGENT_MODE=deterministic` is the default and the path used by tests and CI.
- `AGENT_MODE=llm` is optional and requires `LLM_API_KEY`.
- LLM output is sanitized and constrained to copy/intent suggestions; it cannot change protected action fields.
- No live LLM evaluation was performed without a credential. The live test is opt-in and skipped by default.

## Deployment posture

- The API service runs `alembic upgrade head` before startup.
- A Celery worker definition exists, but the demo Render free plan does not support deploying it.
- Production uses `CELERY_TASK_ALWAYS_EAGER=false`, so queued executions normally require a running worker. If the broker is unreachable, the API falls back to an inline background thread so requests still succeed and work is not stranded.
- Local Docker Compose includes a worker and is the recommended way to demonstrate queued execution.
- Bounded retries apply to rate limits only; ambiguous write timeouts become `uncertain` and require reconciliation before replay.
- Executions stranded in `running` by a process crash are failed after `STALE_EXECUTION_TIMEOUT_SECONDS` (15 minutes by default) on API/worker startup, so they can be retried explicitly.
- Agent tasks stranded in `pending`/`running` by a broker outage or crash are requeued after `STALE_AGENT_TASK_TIMEOUT_SECONDS` (15 minutes by default) on API startup.
- Git auto-connect is configured for the `revenueopsagent` Vercel project; pushes to `main` trigger deployments.

## Scope not yet implemented

- No advanced observability stack, alerting, SLOs, or distributed tracing.
- No rate limiting, fine-grained invitation management UI, or organization switcher.
- No provider webhook ingestion or continuous CRM synchronization.
- No real customer data, production billing, or tenant onboarding automation.

## What is verified

- Backend lint and tests pass.
- Frontend lint, typecheck, and production build pass.
- Database migrations upgrade from base through `0001_initial` and `0002_oauth_and_execution_safety`.
- Demo frontend and API health endpoints respond successfully.
- The same-origin API proxy supports an end-to-end demo login request.
- Pipeline investigations complete end to end through the Vercel proxy, producing findings, recommendations, and approvable actions.
