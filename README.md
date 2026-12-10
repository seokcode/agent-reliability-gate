# ARG — Agent Reliability Gate

> **처음이면**: 실데이터 검증 결과와 사용법을 한 문서로 정리한 [docs/final-validation-and-usage.md](docs/final-validation-and-usage.md) 부터 읽는다.

ARG는 네 영역으로 구성되는 오픈소스 제품입니다: **ARG Web**, **ARG API**, **ARG DB**, **Monitoring**.

- **ARG Web**: 자체 프런트엔드입니다. 브라우저는 ARG API만 호출합니다.
- **ARG API**: 인증/RBAC, 평가 orchestration, 비교와 release decision을 담당합니다. LiteLLM·Langfuse에서 필요한 기능은 SDK/API adapter로 사용합니다. DeepEval은 필수 CI release gate이고, 요청 시 Kubernetes Job으로도 실행합니다.
- **ARG DB**: ARG 소유 PostgreSQL이 기본 데이터 저장소입니다. LiteLLM Proxy와 Langfuse 전체 서버를 선택 설치할 때만 각 upstream 전용 저장소를 추가합니다.
- **Monitoring**: ARG는 표준 metrics/logs/traces를 내보냅니다. 고객의 기존 관측 시스템 연결을 우선하며, Grafana 기반 관측 구성은 선택 프로파일입니다. Grafana는 운영자용 UI이며 ARG Web을 대체하지 않습니다.

## Kubernetes 배포 기준

로컬 개발과 클라우드 배포는 모두 Kubernetes를 대상으로 합니다. 로컬 Kubernetes 클러스터의 설치·관리는 개발자가 담당하고, ARG 배포물은 기존 클러스터에 같은 OCI 이미지와 Kubernetes 배포 계약을 적용하는 방향입니다. Docker Compose와 Terraform은 배포 기준에서 제외합니다.

목표 배포 흐름은 `source → CI/릴리스 게이트 → 이미지 레지스트리 → Kubernetes`입니다. 레지스트리는 provider 선택 사항이며(Zadara 경로에서는 GHCR, AWS는 ECR, GCP는 Artifact Registry), Local 개발 cluster와 클라우드 K3s/K8s에 같은 검증 digest를 배포합니다. 특정 클라우드 서비스를 필수로 두지 않습니다. 레지스트리 중립 원칙은 [core 런북](docs/runbook.md), provider별 절차는 [provider 가이드](docs/cloud/README.md)를 참고하세요.

첫 클라우드 인프라 제공자는 Zadara이며, **단일 노드 K3s에 ARG를 실제 배포하고 공개 HTTPS URL로 E2E 38/38을 검증**했습니다(2026-12-10, main `98aec25`, Helm rev 52, DB `sslmode=verify-full`; 같은 커밋 계열 `2a6c94a`로 로컬 OrbStack K8s 별도 namespace에서도 38/38)(helm install → `/readyz` database:true → E2E; [providers/zadara.md](docs/cloud/zadara.md)). 단일 노드 비HA 개발·검증용 baseline이며 제품 운영 지원이나 고가용성을 의미하지 않습니다. Helm 차트(`deploy/helm/arg`)와 provider 가이드가 저장소에 있습니다. AWS/GCP는 미검증 템플릿([providers/](docs/cloud/README.md))으로, 같은 core 런북을 각 클라우드에서 밟으면 됩니다.

운영자 접속은 provider별로 다릅니다. Zadara 경로는 별도 bastion VM(SSH TCP 443, 승인된 운영자 `/32`만; K3s API 6443은 bastion 사설 IP에서만)을 거쳐 kubectl·PostgreSQL port-forward를 확인했습니다. 실제 주소와 로컬 전용 key 위치는 비공개 인프라 현황 시트의 `접속 정보` 탭에서 관리합니다. provider별 절차는 [provider 가이드](docs/cloud/README.md)를 참고하세요.

## 데이터와 보안 상태

Zadara 배포의 PostgreSQL은 K3s 밖의 **DB 전용 VM**(같은 VPC 사설 IP, 공개 IP 없음)에 있습니다. Zadara에는 관리형 PostgreSQL이 없어 VM을 쓰며, 다른 클라우드는 관리형 DB를 우선합니다. 5432는 K3s 노드에서 오는 TLS(`hostssl`) 연결만 받고, 클라이언트는 전용 CA로 서버 인증서를 검증합니다(`sslmode=verify-full`, 2026-12-10). 앱 계정 `arg_app`의 연결 문자열은 Kubernetes Secret `arg-data/arg-db-external`에 있고, K3s Secret encryption을 활성화했습니다. 실제 비밀값은 Git과 공개 문서에 포함하지 않습니다([providers/zadara.md](docs/cloud/zadara.md) 6절).

이번 baseline에는 별도 외부 Secret Manager를 연동하지 않았습니다. 런타임 자격 증명은 K3s가 암호화하는 Kubernetes Secret으로 관리하며, 고객 관리형 암호화 키나 provider key custody는 확인되지 않았습니다.

Zadara native built-in `gp2` Volume Type 설정은 encryption을 활성으로 보고합니다. zCompute EC2-compatible per-volume `Encrypted` 필드는 `false`로 반환되어 서로 일치하지 않으며, provider-managed key의 custody/고객별 키 통제 여부는 확인되지 않았습니다. 이를 고객 관리형 키 암호화로 표현하지 않습니다. PostgreSQL은 단일 인스턴스이며 HA는 없습니다. 백업은 DB VM 볼륨 스냅샷(수동), `pg_dump` CronJob(K3s 노드 PVC), 운영자가 클라우드 밖으로 복사하는 노드 밖 사본(`deploy/db/offnode-pull.sh`, 자동 주기 아님)입니다. 덤프에서 새 DB로 복구하는 리허설은 2026-12-10에 1회 했습니다(복원 1.95초). 절차와 한계는 [docs/db-protection.md](docs/db-protection.md)를 보세요.

Zadara Kubernetes 파드에서 Upstage `solar-mini4` Chat Completions API 호출이 HTTP 200을 반환했습니다. API key는 `arg-system/upstage-api-key` Kubernetes Secret에 넣었고 테스트 응답 내용은 로그에 남기지 않았습니다. 이는 Zadara에서 외부 모델 API 연결이 되는 smoke 결과이며, 아직 ARG API에 모델 adapter가 통합된 것은 아닙니다.

### 개발자 접속 안내

실제 접속 절차와 점검 방법은 provider 가이드([providers/zadara.md](docs/cloud/zadara.md))에 정리했습니다. 접속 주소와 승인된 자격증명은 내부 인프라 현황 시트의 `접속 정보` 탭에서 관리하고, 공개 Git에는 비밀값을 올리지 않습니다.

도입 전 보안 검토에 쓰는 데이터 흐름과 확인 항목은 [docs/security-review-checklist.md](docs/security-review-checklist.md), 팀 정책 작성법은 [docs/policy-authoring.md](docs/policy-authoring.md) 에 있다.

## 현재 저장소 상태

계획서의 P1–P8 코드를 구현했습니다. 지원 단계: `Planned`(구현·배포·검증 증거 없음), `Preview`(로컬에서 동작, 대상 환경 검증 전), `Validated`(대상 환경에서 같은 핵심 E2E 통과). **Helm 차트·평가 Job 은 로컬 OrbStack K8s + Zadara 단일 노드 K3s 에서 E2E 38/38(2026-12-10) 로 `Validated(단일 노드)`** 입니다(멀티 노드·HA·관리형 K8s 는 여전히 미검증). 테스트 결과에는 실행 환경을 병기합니다(#9). 저장소 기준(`main`)과 인프라 브랜치·프로토타입 보관 결정은 [결정 기록](docs/decisions/2026-12-10-repo-source-of-truth.md)을 보세요.

### 구현 상태

| 영역 | 상태 | 근거 / 한계 |
|---|---|---|
| ARG DB (PostgreSQL, Alembic, 테이블 20개) | Preview | 실제 PostgreSQL 18과 17.11(Zadara와 같은 버전)에서 up/down 왕복, 모델↔마이그레이션 차이 없음 확인 |
| ARG API (RBAC, 승인, 실행, 비교, 결정, override, 감사, 사람 검토 큐) | Preview | pytest: CI(PostgreSQL 17 서비스 포함) 1353 passed · 0 skipped(2026-11-16, main `21cdc45`). DB 없이 로컬에서 돌리면 PostgreSQL 시험 162건이 `ARG_TEST_DATABASE_URL` 없음으로 건너뛰어 1191 passed · 162 skipped 가 된다(#179), `scripts/e2e.py` 38/38(Zadara 운영 공개 URL, 2026-12-10, main `98aec25`) |
| 정책 게이트 `arg gate` (pass/warn/fail/not_ready) | Preview | `tests/test_policy.py`. `policies/default.yaml` 은 데이터셋 지문·임계값이 승인됨(2026-11-15). 지표별 규칙은 [docs/metrics-decision-map.md](docs/metrics-decision-map.md) |
| A 갈래 보조 CLI: `arg gen`(생성형 평가), `arg matrix`(여러 실행 비교), `arg usage`(토큰·비용 합산), `arg rescore`, `arg split`, `arg prompt` | Preview | 단위 시험. 생성형 평가의 적용 범위는 [docs/generated-eval.md](docs/generated-eval.md) |
| B 갈래 PR 점검: `arg pr-check`, `arg scan`/`scan-compare`(Trivy), `arg zap-diff`, `arg web-check`/`web-probe` | Preview | 단위 시험과 이 저장소 PR 에 대한 실행. 알려진 패턴만 본다: [docs/pr-checklist.md](docs/pr-checklist.md), [docs/vuln-scan.md](docs/vuln-scan.md), [docs/web-check.md](docs/web-check.md) |
| 평가 실행: Kubernetes Job | Validated(단일 노드) | 로컬 k3d + Zadara 단일 노드 K3s 에서 API 가 RBAC(arg-api-eval-jobs Role)로 평가 Job 을 실제 생성·스케줄·실행함을 확인. 멀티 노드·HA 미검증 |
| 평가 실행: 로컬 프로세스 | 시험·개발 보조 | 계획서는 Kubernetes Job만 배포 경로로 둔다. LocalExecutor는 시험용이며 기본 실행기는 `noop` |
| ARG Web (React + Vite PWA, API 모드) | Preview | vitest 66개(2026-11-16 실측), 실제 API에 연결해 브라우저에서 수동 확인. 설치 가능성은 재측정하지 않음 |
| Monitoring (`/metrics`, JSON 로그, OTLP trace) | Preview | 라벨과 비밀값·본문 부재 시험. 실제 OTLP collector는 쓰지 않음 |
| OCI 이미지(api/eval/web/pg-client) | Validated(단일 노드) | GHCR 게시, Trivy HIGH·CRITICAL 0(수정 가능 기준), cosign keyless 서명·SBOM attestation 검증, Zadara 에 digest 고정 배포(2026-12-10, Helm rev 53). [docs/image-supply-chain.md](docs/image-supply-chain.md) |
| Helm 차트 `deploy/helm/arg` (Web/API/마이그레이션 hook/Job RBAC/NetworkPolicy/백업 CronJob/번들 PostgreSQL) | Validated(단일 노드) | **로컬 OrbStack K8s + Zadara 단일 노드 K3s 양쪽**에서 `helm install/upgrade` → migrate-job(alembic, 0022) → API/Web Running → `/readyz` database:true → `scripts/e2e.py` 38/38 확인(2026-12-10). Zadara 는 공개 HTTPS URL(Ingress) 경유, 클러스터 밖 DB VM, `sslmode=verify-full`. **단일 노드 한정**(멀티 노드·HA·관리형 K8s 미검증). 한계: [docs/infra-design.md](docs/infra-design.md) |
| 이미지 게시 워크플로 `publish-images.yml` | Preview | 수동 실행으로 release-gate → 게시·스캔·서명까지 성공(run 48561460868). 자동 배포 job 은 꺼 둠 |
| OIDC 로그인, Job 안의 LiteLLM·Langfuse 실제 호출 | **Planned** | 구현·검증 없음 |

자세한 변경 이유는 [docs/log/dev-log.md](docs/log/dev-log.md), 실행 방법은 [docs/runbook.md](docs/runbook.md), **설치 후 첫 사용은 [docs/getting-started.md](docs/getting-started.md)**, **배포(로컬·클라우드·기존 DB/모니터링 연결)는 [docs/deployment.md](docs/deployment.md)**, provider별 절차는 [provider 가이드](docs/cloud/README.md), 보안 규칙과 한계는 [SECURITY.md](SECURITY.md), 라이선스 점검 목록은 [docs/license-notes.md](docs/license-notes.md)를 보세요. 저장소에는 위 구현과 함께 [인프라 설계](docs/infra-design.md)가 있습니다. PostgreSQL 이미지 CVE 재검사 결과와 백업용 클라이언트 이미지는 [docs/image-supply-chain.md](docs/image-supply-chain.md) 2절에 있습니다.

ARG는 상업적 사용을 허용하는 오픈소스로 공개할 계획입니다. Apache-2.0은 제안안이며 최종 라이선스와 권리 확인은 끝나지 않았습니다. 평가·게이트웨이·관측에 쓰는 선택형 upstream 구성요소의 라이선스는 각 배포물의 고정 버전 기준으로 별도 확인해야 합니다(#6).
## 저장소 구성

| 경로 | 내용 |
|---|---|
| `arg/` | Python 패키지: CLI(`arg run/compare/report/gate`), 정책 게이트 `policy.py`, 평가 실행기 `executors.py`, Job 진입점 `job_entry.py`, `api/`(FastAPI), `db/`(SQLAlchemy 모델), `adapters/`(LiteLLM·Langfuse 경계) |
| `migrations/` | Alembic 마이그레이션(ARG PostgreSQL 스키마) |
| `frontend/` | ARG Web (React + Vite PWA). `VITE_ARG_API_URL`이 있으면 API 모드, 없으면 정적 JSON 데모 모드 |
| `policies/` | release 정책(`default.yaml`은 승인 전 기본값) |
| `deploy/docker/` | api / eval / web OCI 이미지 정의 (비루트) |
| `deploy/helm/arg/` | Helm 차트 (Preview: 로컬 k3d 단일 노드에서 설치·E2E 확인, 대상 환경 미검증) |
| `deploy/db/`, `deploy/monitoring/` | DB 백업·복구 확인 스크립트, scrape/OTLP 예시 |
| `scripts/` | `try_it.py`(한 줄 체험), `e2e.py`(실행 중인 API에 대한 20단계 E2E), `make_dev_tokens.py`(개발용 토큰) |
| `tests/` | pytest (`tests/api`, `tests/db`, Helm 차트, import 경계 등) |
| `docs/` | 접속 가이드, GHCR 가이드, [인프라 설계](docs/infra-design.md), [런북](docs/runbook.md), [외부 DB 연결](docs/external-db.md), [모니터링·OTLP 연동](docs/monitoring.md), [지표→결정 매핑](docs/metrics-decision-map.md), [모델 게이트웨이](docs/model-gateway.md), [개발 기록](docs/log/dev-log.md), [라이선스 노트](docs/license-notes.md) |
| `.github/workflows/` | `arg.yml`(고정 fixture 비교·`arg gate` 보고), `publish-images.yml`(태그·수동 실행에서만 GHCR 게시) |

## 직접 실행해 보기 (코드를 몰라도 됩니다)

Docker 와 Python 3 만 있으면 `python scripts/try_it.py` 한 줄로 ARG 를 내 PC 에 띄우고, 승인 전 차단·회귀 차단·예외 승인 흐름을 20단계로 자동 점검하고 화면에서 볼 수 있습니다. 안내: [docs/demo.md](docs/demo.md). (체험용이며 Kubernetes 배포 검증이 아닙니다.)

## 빠른 시작: 접속 → 로그인 → 판단 읽기

ARG Web 은 **리뷰·승인 콘솔**입니다. 코드 CI 가 테스트로 머지를 막듯, ARG 는 AI 품질 회귀로 릴리스를 막습니다. 데이터는 아래 흐름으로 들어오며, 웹에서 프로젝트·데이터셋·실행을 만들거나 GitHub 레포를 연결하지는 않습니다.

```
CI 평가 → API 업로드 → 웹 비교·승인 → PR 게이트
(GitHub    (결과 JSON    (이 콘솔에서     (PR 코멘트 +
 Actions)   을 ARG API)   품질 변화 비교)   commit status)
```

1. **접속**: 배포된 ARG Web 주소(운영자가 안내)로 들어갑니다. 비어 있는 화면에는 "ARG 란?" 소개와 위 흐름 그림이 먼저 보입니다.
2. **로그인**: 이메일·비밀번호로 로그인합니다. 계정은 웹에서 가입하지 않고 CLI 로 만듭니다 — 운영자가 `arg user create-admin --email you@example.com --random` 으로 발급합니다. CI·자동화는 사람 로그인 대신 API 토큰을 씁니다.
3. **데이터 넣기**(비어 있을 때): CI 워크플로(`.github/workflows/arg.yml`)가 평가 결과를 PR 에 코멘트하고, 평가 실행·비교는 `POST /v1/projects/{slug}/runs`·`/comparisons` 로 API 에 올립니다. 한 바퀴를 바로 보려면 실행 중인 API 에 `python scripts/demo_seed.py` 로 실제 레코드를 만듭니다.
4. **판단 읽기**: 로그인 후 프로젝트를 고르고 **비교·결정** 탭에서 release 결정 배지를 봅니다.
   - `pass`(통과) / `warn`(경고, 차단 안 함) / `fail`(실패, 차단) / `not_ready`(판정 불가 — 데이터셋 지문과 정책 기준값이 아직 승인되지 않음).
   - `not_ready` 는 **승인** 탭에서 데이터셋과 정책 기준값을 승인하면 벗어납니다. `fail`·`warn` 은 승인자가 사유와 함께 **예외 승인**할 수 있습니다.
   - 자세한 순서와 예시는 **[docs/getting-started.md](docs/getting-started.md)** 를 보세요.

## 개발 시작

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.lock      # macOS/Linux: .venv/bin/python
.venv/Scripts/python -m pip install --no-deps -e .
PYTHONUTF8=1 .venv/Scripts/python -m pytest -q                 # PostgreSQL 시험은 ARG_TEST_DATABASE_URL 이 있을 때만 실행(없으면 UNVERIFIED 로 건너뜀)
cd frontend && npm ci && npm test && npm run build
```

- 로컬 전체 흐름(컨테이너 단독 실행 + `scripts/e2e.py`)은 [docs/runbook.md](docs/runbook.md)를 따릅니다. 배포 기준은 Kubernetes이며 Docker Compose는 쓰지 않습니다.
- release 결정은 `pass`·`warn`·`fail`·`not_ready` 네 가지이고 `fail`·`not_ready`는 종료 코드 1입니다. 승인된 데이터셋과 기준값이 없으면 항상 `not_ready`입니다.
- 비밀값(키·토큰·DB 주소)은 코드·문서·로그에 넣지 않습니다. 규칙은 [SECURITY.md](SECURITY.md), 기여 방법은 [CONTRIBUTING.md](CONTRIBUTING.md)를 보세요.

## 계획과 설계

기능 경계·검증 기준·현재 인프라 상태는 [인프라 설계](docs/infra-design.md)와 [배포 가이드](docs/cloud/README.md)에서 확인할 수 있습니다.

- 어디에 붙는지(되는 것·안 되는 것): [적용 지점](docs/integration-points.md)
- 직접 만든 것과 붙여 쓰는 것: [경계](docs/architecture-boundary.md)
- CI 실패를 PR 에서 받아 분류(GitHub App): [GitHub App](docs/github-app.md)
- 프롬프트 등록·호출 기록·`arg run --entry`: [SDK](docs/sdk.md)
- 결정 트리·기준 답·단계 판정·측정 결과: [결정 트리](docs/decision-tree.md)
