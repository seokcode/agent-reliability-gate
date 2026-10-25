# Runbook (local, v0.1 Preview)

## Start the full local stack
The deployment baseline is Kubernetes (local developer-owned cluster, then Zadara K3s); Docker Compose is **not** used. The Helm chart lives in `deploy/helm/arg`, but it has never been installed on a real cluster, so a cluster install is **unverified**.

Developer smoke without a cluster (single containers, not a deployment path):
```bash
python scripts/make_dev_tokens.py          # hashes -> scripts/secrets/tokens.json, plaintext -> scripts/secrets/tokens.env (git-ignored)
docker run -d --name arg-pg --network <net> -e POSTGRES_USER=arg -e POSTGRES_DB=arg -e POSTGRES_PASSWORD=<pw> postgres:17
docker build -f deploy/docker/Dockerfile --target api -t arg-api:dev .
docker run --rm --network <net> -e ARG_DATABASE_URL=postgresql+psycopg://arg:<pw>@arg-pg:5432/arg arg-api:dev alembic upgrade head
docker run -d --network <net> -p 127.0.0.1:18000:8000 -e ARG_DATABASE_URL=... -e ARG_API_TOKENS_FILE=/run/secrets/tokens.json -v <abs path>/scripts/secrets/tokens.json:/run/secrets/tokens.json:ro --read-only --tmpfs /tmp --cap-drop ALL arg-api:dev
set -a; . scripts/secrets/tokens.env; set +a; python scripts/e2e.py --api http://127.0.0.1:18000
```
PostgreSQL 17 matches the version running on Zadara (17.11).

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

## Backup and restore
In a cluster the Helm chart can run a backup CronJob and a one-off restore rehearsal Job (`backup.enabled`, `backup.restoreRehearsal.enabled`; see `docs/infra-design.md`). The scripts below are the workstation equivalent.

`ARG_PG_EXEC="docker exec -i <db container>"` (or `kubectl -n arg-data exec -i <pod> --`), then `deploy/db/backup.sh <file>` and `deploy/db/restore_check.sh <file>` (restores into a temporary database, compares the row counts of the 9 tables, drops it). Backup schedule, retention and encryption for real environments are infrastructure decisions and are not defined here.

## Observability
`/metrics` (Prometheus, internal only), JSON logs on stdout with `request_id` / `trace_id`, OTLP traces when `OTEL_EXPORTER_OTLP_ENDPOINT` is set. See `deploy/monitoring/`.
