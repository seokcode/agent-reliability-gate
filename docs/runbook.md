# Runbook (core, provider-무관)

> 이 문서는 **어느 클라우드에서나 동일한** 배포 절차의 뼈대다. 클라우드별로 다른 점(인스턴스 생성, 네트워크, 레지스트리 선택, L7 진입점)은 [providers/](providers/README.md)에서 다룬다. Zadara는 실제 배포·E2E 검증을 마쳤다([providers/zadara.md](providers/zadara.md)).

## 이미지 준비 (레지스트리 중립 원칙)

ARG는 특정 레지스트리에 묶이지 않는다. GHCR·ECR·Artifact Registry 중 무엇을 쓰든, 또는 레지스트리 없이 노드 containerd에 직접 import하든, 다음 원칙은 동일하다:

- **배포는 불변 digest로.** `latest`를 릴리스 식별자로 쓰지 않는다. 사람이 읽을 태그(`sha-<commit>`)는 탐색용으로만.
- **멀티아키.** 게시 이미지는 `linux/amd64,linux/arm64`로 빌드해 어느 노드 arch든 맞는 변형을 받게 한다(#37). 로컬 개발 기본은 워크스테이션 네이티브 arch(Apple Silicon = arm64).
- **플랫폼 일치.** 레지스트리 없이 노드에 import할 때는 노드 arch에 맞춰 빌드하고 `--platform`을 명시한다. arch가 어긋나면 CRI가 조용히 무시하고 pull로 폴백한다(함정, [zadara.md](providers/zadara.md) 참고).
- **토큰 안전.** 레지스트리 자격증명은 로컬 secret manager나 추적 안 되는 환경변수에만. Git·shell history·명령 리터럴·공유 문서에 넣지 않는다.

레지스트리별 구체 명령(GHCR push/pull, ECR, Artifact Registry)은 해당 [provider 가이드](providers/README.md)에 있다.

## Start the full local stack
The deployment baseline is Kubernetes (local developer-owned cluster, then a cloud K3s/K8s); Docker Compose is **not** used. The Helm chart lives in `deploy/helm/arg`. A real-cluster install has been **verified on Zadara zCompute** (single-node K3s, `/readyz` database:true, E2E 20/20 — see [providers/zadara.md](providers/zadara.md)). Other providers (AWS, GCP) are **unverified templates** until someone runs them.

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
