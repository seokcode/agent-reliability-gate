# Runbook (운영 레퍼런스, provider-무관)

> 이 문서는 ARG를 **운영·사용하는 중에 참고**하는 레퍼런스다 — 릴리스 게이트 결정의 의미, 흔한 실패 대응, 백업/복구, 관측. **설치·배포 절차가 아니다**: 배포는 [로컬](local.md)·[클라우드](cloud/README.md), 체험은 [demo.md](demo.md), 설계는 [infra-design.md](infra-design.md)를 보라.

## 이미지 식별 원칙 (레지스트리 중립, 요약)

ARG는 특정 레지스트리에 묶이지 않는다. GHCR·ECR·Artifact Registry 중 무엇을 쓰든, 또는 레지스트리 없이 노드 containerd에 직접 import하든, 다음 원칙은 동일하다:

- **배포는 불변 digest로.** `latest`를 릴리스 식별자로 쓰지 않는다. 사람이 읽을 태그(`sha-<commit>`)는 탐색용으로만.
- **멀티아키.** 게시 이미지는 `linux/amd64,linux/arm64`로 빌드해 어느 노드 arch든 맞는 변형을 받게 한다(#37). 로컬 개발 기본은 워크스테이션 네이티브 arch(Apple Silicon = arm64).
- **플랫폼 일치.** 레지스트리 없이 노드에 import할 때는 노드 arch에 맞춰 빌드하고 `--platform`을 명시한다. arch가 어긋나면 CRI가 조용히 무시하고 pull로 폴백한다(함정, [zadara.md](cloud/zadara.md) 참고).
- **토큰 안전.** 레지스트리 자격증명은 로컬 secret manager나 추적 안 되는 환경변수에만. Git·shell history·명령 리터럴·공유 문서에 넣지 않는다.

레지스트리별 구체 명령과 배포 절차는 [배포 대상 가이드](cloud/README.md)·[local.md](local.md)에 있다.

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
In a cluster the Helm chart can run a backup CronJob and a one-off restore rehearsal Job (`backup.enabled`, `backup.restoreRehearsal.enabled`; see `infra-design.md`). The scripts below are the workstation equivalent.

`ARG_PG_EXEC="docker exec -i <db container>"` (or `kubectl -n arg-data exec -i <pod> --`), then `deploy/db/backup.sh <file>` and `deploy/db/restore_check.sh <file>` (restores into a temporary database, compares the row counts of the 9 tables, drops it). Backup schedule, retention and encryption for real environments are infrastructure decisions and are not defined here.

## Observability
`/metrics` (Prometheus, internal only), JSON logs on stdout with `request_id` / `trace_id`, OTLP traces when `OTEL_EXPORTER_OTLP_ENDPOINT` is set. See `deploy/monitoring/`.

### Trace store 중립성·장애 격리 (#25)
외부 trace store(Langfuse 등)는 **선택적·best-effort**다. 설계 보장:
- **미설정/부분설정 시 no-op**: `LANGFUSE_HOST`+public/secret key 가 모두 있어야 활성화되고, 아니면 `NullTraceStore` 가 쓰여 trace/score 전송만 생략된다(핵심 gate 흐름 유지). `tests/test_trace_store.py` 로 고정.
- **장애 비전파**: 활성 구현도 백엔드 호출 실패를 삼켜 `False`/`None` 을 돌려준다 — 관측 백엔드가 다운돼도 release decision 이 실패로 전파되지 않는다.
- **데이터 경계**: trace store 를 켜면 평가 generation 의 메타데이터(모델·지연·score)가 외부 백엔드로 나간다. 응답 본문 원문은 저장하지 않는다(결과에 본문 미포함, E2E 로 확인). 프롬프트/비용이 외부로 나가는 범위를 운영 환경에서 확인하고, 민감 환경은 trace store 를 끄거나 자체 호스팅한다.
- **교체 가능성**: `TraceStore` Protocol 뒤 구현이라 다른 백엔드로 교체 가능. 표준(OpenTelemetry) 기반 백엔드 연결은 #45/#46 에서 다룬다(벤치마킹→자체구현 방향).
