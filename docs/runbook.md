# Runbook (local, v0.1 Preview)

## Start the full local stack
See [deploy/local/README.md](../deploy/local/README.md): `make_tokens.py` → `docker compose up -d --build` → `scripts/e2e.py`.

## Release decision semantics
| decision | meaning | CI exit code | override |
|---|---|---|---|
| pass | all enforced rules satisfied | 0 | n/a |
| warn | only warn-severity rules breached | 0 | approver, with reason |
| fail | an enforced rule failed, or input was malformed / non-comparable / missing a required metric | 1 | only enforced metric-threshold fail/warn |
| not_ready | dataset digest or thresholds not approved yet | 1 (`--allow-not-ready` only for PR comments) | never |

Precedence: fail > not_ready > warn > pass. Gate mode is report first; switch a policy to enforce only after the dataset and thresholds are approved.

## Common failures
- `not_ready`: approve the dataset (by digest) and the policy thresholds in the Web "승인" tab or via the API (approver role, evidence required).
- Run stuck in `running`: the API reconciles on read — an executor that ended without uploading a result becomes `failed`; past `ARG_RUN_TIMEOUT_SECONDS` it becomes `timed_out`. Use retry to start a new run (the old record is kept).
- Evaluation Job cannot reach the API: check `ARG_API_INTERNAL_URL` and the Job token Secret.
- A required metric (for example `safety`) is missing from a result: the default policy returns `fail` unconditionally; re-run with a runner that emits it.

## Backup and restore (local draft)
`deploy/db/backup.sh <file>` then `deploy/db/restore_check.sh <file>` (restores into a temporary database, compares the row counts of the 9 tables, drops it). Backup schedule, retention and encryption for real environments are infrastructure decisions and are not defined here.

## Observability
`/metrics` (Prometheus, internal only), JSON logs on stdout with `request_id` / `trace_id`, OTLP traces when `OTEL_EXPORTER_OTLP_ENDPOINT` is set. See `deploy/monitoring/`.
