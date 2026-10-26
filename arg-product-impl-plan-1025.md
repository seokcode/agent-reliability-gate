# ARG 제품(Web/API/DB/Monitoring) 구현 계획 — 2026-10-25

> **독자**: ARG 제품 개발 담당자와 구현자. 복잡도에 따라 Claude Bedrock Haiku/Sonnet/Opus를 사용하고, 인프라 운영 검토는 Kiro opsfield에 맡긴다. Codex가 저장소 근거 확인과 최종 검증을 책임진다.
> **근거**: 사용자가 정한 ARG 인프라 경계(Web/API/DB/Monitoring)와 로컬·Zadara 배포 목표, 현재 작업공간의 설계 문서와 Zadara 배포 상태를 대조했다. 저장소에는 README·이 기획서·GHCR 안내만 추적되며 ARG 제품 구현은 없다. 2026-10-25 Zadara에 단일 노드 K3s와 PostgreSQL 기반 DB를 배포하고 Upstage Solar 연결 smoke를 확인했지만 ARG Web/API와 제품 schema는 아직 구현되지 않았다.
> **역할**: 제품 개발 담당 = ARG Web/API, DB 스키마, 평가 Job, 정책 게이트. 인프라 담당 = 로컬 개발자 소유 Kubernetes와 Zadara Kubernetes에 공통 배포하는 Kubernetes/Helm 경로, 저장소·모니터링 연동, 백업·복구 검증.

## 1. 아키텍처가 요구하는 것 vs 지금 코드 (실행확인·문서확인 구분)

ARG의 상위 제품 기능은 **ARG Web / ARG API / ARG DB / Monitoring 네 가지**다. 자체 프론트엔드는 ARG Web이고, 평가 Job·정책 게이트·업스트림 연동은 ARG API 기능이다. 인프라 제공자는 제품 기능과 별도 계층이며, 로컬과 클라우드 모두 Kubernetes를 배포 대상으로 한다. 개발자는 로컬 Kubernetes 클러스터를 준비하고, 첫 클라우드 제공자는 Zadara다. AWS/GCP는 후속 provider adapter 대상으로 둔다.

| 상위 기능 | 포함 범위 | 구현 계획 | 현재 확인된 제품 코드 | 판정 |
|---|---|---|---|---|
| **ARG Web** | 자체 frontend. 브라우저는 ARG API만 호출하고 upstream OSS나 DB에 직접 연결하지 않음 | P6 | 현재 저장소에 Web source/build가 없음. 첨부 자료의 React+Vite 언급은 구현 저장소에서 재확인 필요 | 구현 범위: UI/API 연동과 빌드 산출물 |
| **ARG API** | 인증/RBAC, orchestration, 비교·정책 게이트, 허용 목록에 든 LiteLLM·Langfuse 기능 adapter, DeepEval CI release gate와 일회성 평가 실행 | P2–P4 | 현재 추적되는 것은 합성 fixture 평가 gate이며 제품 API·upstream adapter는 없음 | 구현 범위: API·adapter·blocking gate·실행 경계 |
| **ARG DB** | ARG 소유 PostgreSQL 기본 저장소와 큰 평가 산출물용 선택 artifact/object storage. 프로젝트·멤버·데이터셋·정책·실행·비교·결정·감사 메타데이터 | P1 | Zadara `arg-data` namespace에 PostgreSQL 17.11과 30 GiB PVC를 배포·접속 검증. 제품 schema·migration은 아직 없음 | 구현 범위: 자체 PostgreSQL schema와 migration |
| **Monitoring** | ARG·Kubernetes·PostgreSQL telemetry. 기존 Grafana/OTel 수집기 연동을 기본 경로로 제공하고, 선택형 자체 모니터링은 Grafana + Alloy + Prometheus + Loki + Tempo와 사전 구성 datasource·dashboard·기본 alert를 제공. Mimir는 장기·다중 클러스터 저장이 필요할 때만 선택 | P5 | 현재 ARG instrumentation/collector 연동 workload는 배포되지 않음 | 구현 범위: 앱·Kubernetes·DB telemetry와 Grafana 연동 |

**실제 배포 baseline (2026-10-25)**: Zadara zCompute의 Ubuntu 22.04 `z2.large` 단일 노드에 K3s `v1.35.9+k3s1`를 설치했다. 운영자용 `z2.medium` bastion은 승인된 운영자 `/32`에서 TCP 443만 허용하고, K3s API TCP 6443은 bastion 사설 IP `/32`에서만 허용한다. bastion 경유 kubectl 접근과 `arg-data`의 PostgreSQL 17.11·30 GiB PVC를 검증했다. PVC는 전용 80 GiB block volume을 `/var/lib/rancher/k3s/storage`에 mount한 뒤 K3s `local-path`를 사용한다. DB는 ClusterIP와 namespace 범위 NetworkPolicy로 제한하며 계정은 SCRAM 인증과 Kubernetes Secret을 사용한다. K3s Secret encryption은 `Enabled` 상태다. `arg-system/upstage-api-key` Secret을 사용한 파드에서 `solar-mini4` Chat Completions API가 HTTP 200을 반환했다. 이는 외부 모델 연결 확인이며 ARG API 통합은 아니다.

Zadara native built-in `gp2` Volume Type 설정은 encryption 활성 상태를 보고한다. zCompute EC2-compatible `Encrypted` 필드는 `false`라 결과가 일치하지 않으며, provider-managed key custody와 고객별 키 통제는 확인되지 않았다. 이 구성을 고객 관리형 키 암호화로 표현하지 않는다. PostgreSQL image는 digest와 Sigstore 서명을 검증했지만 linux/amd64 Docker Scout 검사에서 `0 Critical / 3 High`가 확인됐고 Debian Trixie 수정 패키지는 아직 없다. 단일 노드라 HA가 없고 database backup/restore rehearsal도 미실행이다. ARG Web/API, 제품 DB schema/migration, DeepEval release gate, ARG telemetry와 Grafana는 배포되지 않았으므로 ARG 제품 profile은 `Planned`, 인프라·DB·Solar smoke는 `Preview`로 따로 표시한다.

**공통 제공 작업**: P7은 Local/Zadara Kubernetes 배포 계약, P8은 E2E·공개 준비다. 둘은 다섯 번째/여섯 번째 제품 기능이 아니라 네 기능을 제공하고 검증하는 공통 작업이다. “로컬·클라우드 100% 지원”은 목표로 삼되, 지원 OS·필수 외부 의존성·기능별 E2E 통과 전에는 보장 문구로 쓰지 않는다.

**이번 계획에서 고정할 경계**
1. 제품의 상위 기능은 **ARG Web / ARG API / ARG DB / Monitoring** 네 가지다. DeepEval 평가 Job·정책 게이트·LiteLLM/Langfuse adapter는 ARG API에 포함된다.
2. LiteLLM·Langfuse·DeepEval은 ARG API가 필요한 기능을 지원 SDK/API로 소비한다. 기본 배포에서 세 제품을 각각 상시 backend 서버로 두지 않는다. 중앙 모델 라우팅·가상 키·예산 관리가 필요할 때 LiteLLM Proxy를 선택적으로 켠다. Langfuse 자체 저장소/UI가 필요한 환경은 선택 통합으로 둔다.
3. 기본 저장소는 ARG 소유 PostgreSQL이다. LiteLLM Proxy를 켤 때만 LiteLLM용 DB를 추가하고, 자체 Langfuse 서버를 켤 때만 Langfuse의 PostgreSQL·ClickHouse·Redis·object storage를 별도 서비스 저장소로 둔다. DeepEval은 자체 DB가 없다.
4. DeepEval은 매 release CI에서 필수 blocking gate로 실행한다. 승인된 ARG 데이터셋과 threshold가 준비되기 전에는 점수를 report로 남기되 release 결정을 `not_ready`로 고정하고 release를 통과시키지 않는다. 승인 이후에는 실행·결과 형식 오류와 승인된 정책 위반을 차단한다.
5. 기본 사용에 Grafana/Loki/Tempo/Mimir 전체 설치를 요구하지 않는다. ARG는 Prometheus scrape와 OTLP를 통한 metrics·logs·traces를 내보내고 고객의 기존 수집기로 보낼 수 있게 한다. 자체 Grafana 프로파일에서는 Grafana가 운영자용 관측 UI이며 ARG 제품 Web을 대체하지 않는다. Alloy가 앱·Kubernetes 로그/telemetry를 수집하고, Prometheus·Loki·Tempo가 데이터를 저장·조회한다. PostgreSQL exporter와 Kubernetes 지표도 연결하고 dashboard·기본 alert를 사전 구성한다. Mimir는 다중 클러스터/장기 보관 요구가 생길 때만 추가한다.

## 2. 이번 계획의 범위
- **포함**: 네 기능(자체 ARG Web, ARG API, ARG 소유 PostgreSQL, Monitoring)의 핵심 흐름 + DeepEval 필수 CI gate/일회성 실행기 + 로컬 개발자 소유 Kubernetes + Zadara 우선 Kubernetes 배포 계약.
- **배포 기본값**: Local Kubernetes와 Zadara Kubernetes에 동일 OCI image digest 및 Kubernetes chart/manifests로 ARG Web/API/PostgreSQL을 설치한다. DeepEval은 API/CI가 요청할 때 실행하는 일회성 프로세스/Job이고, 기본 제품 배포에 상시 DeepEval 서버는 없다. ARG DB는 자체 PostgreSQL이며 외부 DB는 선택 연결이다.
- **인프라 제공자**: 제품의 네 기능은 Zadara에 종속되지 않게 설계하고, 첫 클라우드 배포 adapter는 Zadara zCompute/Kubernetes다. 로컬과 Zadara 배포는 같은 앱 이미지·DB schema/API 계약을 사용하며, 둘 다 Kubernetes를 실행 대상으로 한다. AWS/GCP는 후속 adapter이며 현재 지원 완료로 표현하지 않는다.
- **선택 프로파일**: 고객이 원할 때 LiteLLM Proxy, 자체 Langfuse backend, Grafana 관측 번들을 추가한다. 기존 고객 Grafana/OTel endpoint 연결도 지원한다.
- **제외**: upstream 프로젝트 소스의 무단 복사/포크, 제품 기본값에서의 상시 DeepEval 서버, DB 없는 외부 의존형 기본 설치, 운영 OIDC/SSO 실제 연동(인터페이스와 최소 API RBAC은 구현), 승인 데이터셋과 threshold의 최종 승인은 사람 결정.
- **인프라 경계**: 제품 저장소는 네 기능의 OCI 이미지·DB migration·Kubernetes 배포 계약을 소유한다. 로컬 cluster 준비는 개발자 책임이며 ARG workload 설치는 Kubernetes로 한다. 첫 클라우드 제공자는 Zadara다. 현재 baseline은 단일 노드 K3s이며 cluster 생성·보안·workload 설치는 서로 다른 단계다. Terraform은 사용하지 않는다. AWS/GCP는 향후 provider adapter 대상이다.

지원 단계는 `Planned`(구현·배포·검증 증거를 아직 확보하지 않은 상태), `Preview`(배포·smoke만 통과), `Validated`(같은 핵심 conformance suite 통과)로 표시한다. ARG 제품 배포 프로파일(Local/Zadara)은 `Planned`다. Zadara의 빈 Kubernetes infrastructure baseline과 bastion은 `Preview`로 분리해 기록한다. 특정 OS·아키텍처도 실제 테스트 전에는 지원 대상으로 약속하지 않는다.

| 배포 프로파일 | 기본 제공 | 외부 전제 | 상태와 완료 기준 |
|---|---|---|---|
| **Local Kubernetes** | ARG Web + ARG API + 자체 PostgreSQL + 평가 Job. Grafana는 선택 | 개발자가 준비한 Kubernetes cluster/context와 image registry 접근. 모델 평가는 로컬 추론 endpoint 또는 사용자가 설정한 외부 endpoint 필요 | **제품은 Planned**. 개발자 소유 K8s에 설치부터 동일 핵심 E2E까지 검증. 현재 OrbStack은 별도 개발 cluster이며 ARG 제품 배포 증거가 아님 |
| **Zadara (첫 클라우드)** | Local과 같은 ARG image digest·DB schema/API를 Zadara K3s에 배포 | 검증된 계정·site/project·zone·quota·CIDR·저장소·접근 조건. 값을 공통 기본값으로 가정하지 않음 | **인프라·PostgreSQL·Solar 연결 Preview; ARG 제품은 Planned**. DB 접속과 PVC는 확인했지만 제품 workload·backup/restore·E2E는 미검증이며 HA/운영 보장은 별도 |
| **AWS/GCP** | 이후 provider adapter | 대상 계정/네트워크별 별도 입력 | **Planned**. 해당 프로파일 conformance suite 전까지 지원 완료로 표시하지 않음 |

로컬 개발자는 보유한 Kubernetes 구현(예: OrbStack Kubernetes, kind, k3d 또는 Minikube)을 선택해 cluster/context를 준비한다. ARG는 로컬에서도 Docker Compose로 실행하지 않는다. 개발자가 cluster를 준비한 뒤 제품 설치 도구가 namespace·workload·Secret 참조·PVC를 Kubernetes API에 적용하는 것을 목표로 한다.

## 3. 결정이 필요한 것 (구현 전에 권장 기준)
| # | 결정 | 권장 기준 |
|---|---|---|
| D1 | release gate와 품질 threshold | CI마다 DeepEval을 필수 blocking gate로 실행한다. 실행/스키마 오류는 항상 차단한다. 승인 데이터셋·threshold 확정 전에는 점수를 report로 남기되 release를 `not_ready`로 차단하며, 승인 후 정책 위반도 enforce한다. |
| D2 | API 기술 | Python FastAPI + SQLAlchemy 2 + Alembic + psycopg 3. 기존 ARG Python 패키지와 CLI 로직을 재사용한다. |
| D3 | 인증 | v0.1은 서버 측 API 토큰과 프로젝트별 viewer/evaluator/approver/admin RBAC. 운영 OIDC는 후속 구현이며, 브라우저에 upstream 키를 노출하지 않는다. |
| D4 | 업스트림 의존성 | LiteLLM·Langfuse SDK/API와 DeepEval을 버전 고정하고 adapter 경계 뒤에서 사용한다. 구현 전에 필요한 기능·endpoint allowlist를 확정하고 adapter 밖 직접 import를 금지한다. Langfuse 미설정 시 trace 전송만 생략되고 핵심 기능은 계속 동작해야 하며, DeepEval gate는 Confident AI SaaS 계정 없이 실행되어야 한다. upstream 소스는 복사하지 않는다. |
| D5 | 배포 책임 | 제품 저장소는 네 기능 이미지·migration·Kubernetes chart/manifest 계약을 소유한다. 로컬 cluster는 개발자가 준비하고 Zadara 우선 workload 배포는 Kubernetes API를 사용한다. Terraform은 배포 경로에서 제외한다. AWS/GCP는 후속 provider adapter다. GHCR을 기본 OCI registry로 사용하고, 설치 전에 image digest와 registry 권한을 고정·검증한다. |
| D6 | 상업적 오픈소스 라이선스 | ARG 코드는 상업적 사용·수정·재배포를 허용하는 OSI 승인 라이선스를 채택한다. 권리·기여자 조건을 확인한 뒤 Apache-2.0을 우선안으로 확정한다. 공개 전 각 고정 의존성/image/chart 버전의 license allowlist, SPDX·SBOM·NOTICE를 확인한다. optional profile의 별도 의무를 분리해 고지하며, Enterprise/EE 전용 코드는 기본 제품에 포함하지 않는다. 최종 법률/권리 확인 전에는 완료로 표시하지 않는다. |

## 4. 작업 목록 (구현 순서와 완료 기준)

### 실행 규칙
- 실제 제품 저장소의 현재 branch와 코드 구조를 먼저 확인하고, 첨부 계획의 경로·테스트 수를 그대로 사실로 간주하지 않는다.
- 비밀값은 환경변수 또는 권한 제한 Secret으로만 전달한다. 코드·문서·로그·브라우저 번들에 API 키나 DB 비밀번호를 넣지 않는다.
- 기존 CLI/Web 동작과 테스트를 유지한다. 변경 이유와 검증은 제품 저장소 작업 이력에 기록한다.
- 프롬프트/응답 본문을 metrics·일반 logs·span attributes에 넣지 않는다. 필요한 평가 상세는 승인된 artifact 저장소와 접근 제어로 제한한다.
- ARG Web은 ARG API만 호출한다. ARG API가 ARG DB와 업스트림 SDK/API를 사용한다.

### P1. ARG PostgreSQL 스키마와 마이그레이션 (1.5일)
- arg/db/models.py와 migrations/를 추가하고 Alembic으로 빈 DB 생성·업그레이드를 관리한다.
- 주요 테이블: projects, workspaces, members, datasets, policies, evaluation_runs, comparisons, release_decisions, audit_log. 기본 키는 UUID, 생성/수정 시각을 기록한다.
- evaluation_runs에는 상태·executor·모델/정책 참조·정규화 결과 요약·artifact URI를 저장한다. 프롬프트/응답 전체와 큰 파일은 DB 행에 넣지 않는다.
- 기본 프로파일은 ARG 전용 PostgreSQL을 로컬과 클라우드에 함께 배포한다. 외부 PostgreSQL은 선택 override다. Langfuse/Proxy 선택 프로파일의 DB는 ARG DB와 분리한다.
- 검증: 실제 PostgreSQL에서 upgrade head → 필수 테이블 확인 → downgrade base → 재 upgrade. Postgres가 없으면 테스트 skip을 성공으로 오인하지 않고 미검증으로 표시한다.
- 완료 기준: 빈 DB의 마이그레이션이 재현 가능하고, 프로젝트·실행 요약·결정·감사 데이터가 저장/조회된다.

### P2. 정책 게이트와 CI release 차단 (1일)
- policies/default.yaml의 버전·모드·필수 승인 데이터셋·metric threshold를 검증한다.
- 비교 결과의 within_noise를 반영해 pass/warn/fail과 이유를 생성한다. 누락 데이터·비교 불가·실행 실패는 명시적으로 실패 처리한다.
- DeepEval은 release마다 필수 blocking job으로 실행한다. evaluator 실행 실패·잘못된 결과·승인된 정책 위반은 release를 차단한다.
- 승인 데이터셋/threshold가 준비되기 전에는 점수를 report로 남기되 release 결정은 `not_ready`이고 CI release job은 실패한다. 승인과 보정 근거를 기록한 뒤 품질 threshold를 enforce한다.
- 테스트: 승인된 기준에서 개선/동일/허용 범위 내 흔들림은 pass, threshold 초과 하락은 fail, 심각도 warn 항목은 warn. 미승인 데이터셋/threshold는 점수와 무관하게 `not_ready`이며 release 종료 코드는 0이 아니다.

### P3. ARG API와 업스트림 adapter (2일)
- arg/api/app.py에 FastAPI 앱을 만들고, 설정은 환경변수와 Secret으로 주입한다.
- 기본 엔드포인트: health/readiness, project·dataset·policy CRUD, evaluation run 제출/조회/취소, comparison 생성/조회, release decision 생성/override, review queue, audit 조회.
- 구현 전 LiteLLM/Langfuse에서 사용할 기능과 SDK/API endpoint allowlist를 명시한다. LiteLLM은 ARG API 내부 ModelGateway adapter에서 필요한 모델 호출 기능을 사용한다. 기본은 SDK 호출이며 LiteLLM Proxy URL은 선택 설정이다.
- Langfuse adapter는 허용 목록에 든 trace/score 기능만 연결한다. ARG의 실행 상태·정규화 결과·감사 기록의 원본은 ARG DB다. 기존 또는 선택 self-host Langfuse를 설정할 수 있지만, 설정하지 않아도 핵심 흐름은 동작해야 한다.
- DeepEval은 HTTP 요청 worker에 장시간 묶지 않는다. API가 실행 레코드를 만들고 CI 또는 일회성 executor에 평가를 넘긴다. 기본 CI gate와 평가 결과 저장은 Confident AI SaaS 없이 동작해야 한다.
- contract tests와 import/lint 규칙으로 adapter 밖 upstream 직접 사용이 없음을 확인한다.
- 권한 없는 프로젝트 접근은 403, 모든 쓰기 요청은 actor·action·target을 audit_log에 남긴다. 모든 upstream 키는 서버 쪽에서만 읽는다.
- 테스트: API 권한 거부, project 경계, 감사 로그, DB migration, evaluator 오류, 비교·결정 흐름 E2E.

### P4. 평가 실행기: Kubernetes Job 및 필수 CI gate (1.5일)
- 개발 중에도 평가 실행 환경을 Kubernetes Job으로 맞춘다. release blocking CI gate는 CI runner에서 별도 실행할 수 있지만, 클러스터 내 요청형 평가는 Kubernetes Job을 사용한다.
- KubernetesExecutor는 batch/v1 Job을 arg-eval namespace에 생성한다. Job에는 고정 이미지, 자원 제한, backoffLimit 0, 종료 후 TTL, 최소 서비스 계정 권한을 둔다.
- Job은 DeepEval 라이브러리를 실행하고 DB에 직접 연결하지 않는다. 상태·정규화 결과는 API를 통해 ARG DB에 저장하고 상세 artifact는 설정된 파일/object storage에 둔다.
- DeepEval release gate는 매 release마다 필수 CI job으로 실행하고 실패하면 배포를 막는다. 서비스 중 요청형 평가는 Local/Zadara 모두 Kubernetes Job으로 실행한다. CI runner의 구현 방식은 배포 workload와 별도다.
- 완료 기준: 로컬 Kubernetes에서 제출→Job 실행→결과 저장, Job 권한·manifest·resource 제한 검증, 취소/재시도/시간 초과가 상태에 반영된다.

### P5. ARG 계측과 선택 모니터링 연동 (1일)
- 요청 수/지연, 평가 실행 수/시간, gate 결정 수를 낮은 cardinality label로 노출한다. 구조화 JSON logs와 OpenTelemetry traces를 지원한다.
- OTLP endpoint와 인증은 설정값이다. endpoint가 없을 때 제품 기능이 멈추지 않게 한다.
- 고객이 운영 중인 Grafana/OTel 수집기로 바로 보낼 수 있게 앱 `/metrics` scrape 및 OTLP 설정 예제를 제공한다. 자체 관측 프로파일은 Grafana + Alloy + Prometheus + Loki + Tempo이며 Mimir는 다중 클러스터 장기 보관 때만 선택한다. 앱 metrics/logs/traces에 더해 Kubernetes node/pod/state metrics와 PostgreSQL exporter를 사전 수집하고 Grafana dashboards/기본 alerts에 연결한다. Grafana는 운영자 권한으로 접근하며 ARG Web/사용자 RBAC와 분리한다.
- span·로그·metric label에 prompt/response 원문, 키, 사용자 개인정보를 넣지 않는다. trace_id·run_id·project ID만 필요한 범위에서 사용한다.
- 완료 기준: metrics endpoint와 OTLP 전송을 테스트 receiver로 확인하고, 앱·Kubernetes·PostgreSQL datasource가 Grafana dashboard에 표시되며 기본 alert rule이 로드되는 것을 확인한다. prompt/response와 secret은 수집 telemetry에 나타나지 않아야 한다. 고객 소유 Grafana를 쓸 때도 같은 계측 계약으로 연결한다.

### P6. Web을 ARG API에 연결 (1.5일)
- frontend/src/api.ts를 통해 Web이 ARG API를 호출한다. VITE_ARG_API_URL이 설정되지 않은 기존 정적 데모 동작은 테스트와 명시된 demo mode에서만 유지한다.
- 프로젝트/데이터셋 승인, 실행 상태, base/head 비교, 정책 결정(pass/warn/fail), 사람 검토 큐를 제품 UI에 표시한다.
- 브라우저는 LiteLLM·Langfuse·DB endpoint에 직접 연결하지 않는다. API token은 개발용으로만 안전한 session scope에 두고 운영은 OIDC로 교체 가능하게 한다.
- API 결과와 평가 데이터는 기본적으로 service worker의 오프라인 cache에 저장하지 않는다. 사용자 권한별 화면·행동을 확인한다.
- 테스트: 권한별 화면, API 오류/로딩, release decision 배지, 기존 데모 모드, API mode mock.

### P7. OCI 이미지·Kubernetes 배포 계약 (1일)
- Web/API/eval-job OCI 이미지를 비루트 사용자와 고정 dependency로 빌드하고 ARG PostgreSQL chart/manifests를 제공한다. 로컬과 클라우드의 유일한 workload 배포 기준은 Kubernetes다.
- 개발자가 준비한 로컬 Kubernetes와 Zadara K3s에 동일 digest의 ARG 이미지·DB·health checks를 Helm/chart 또는 고정 manifest 계약으로 설치한다. 이후 단일 install 명령을 제공하되 기존 cluster, registry 접근, target network/quota 준비를 자동으로 가정하지 않는다. ARG DB는 Kubernetes PVC를 사용하는 기본 구성이다.
- 배포 흐름은 `레지스트리 → Kubernetes cluster`다. image tag로 빌드·게시하더라도 배포 manifest에는 검증한 immutable digest를 기록한다. 레지스트리 중립 원칙은 [core 런북](docs/runbook.md), provider별 게시 절차는 [provider 가이드](docs/providers/README.md)에 둔다.
- Terraform은 사용하지 않는다. 현재 Zadara K3s와 PostgreSQL 인프라 baseline은 zCompute API 및 Kubernetes API로 배포했다. ARG 앱 image/chart가 없어 Web/API와 제품 workload는 아직 설치하지 않았다. cluster 생성 자동화는 별도 후속 작업이며 필요 시 zCompute AWS-compatible API를 직접 client/CLI로 호출한다. AWS CLI는 그 API의 client일 뿐 AWS 계정·리소스를 뜻하지 않는다.
- 현재 Zadara K3s는 1-node 개발·검증용 비HA baseline이다. site·project·zone·CIDR·quota는 target에서 확인하고 공통 기본값으로 고정하지 않는다. native `gp2` Volume Type은 encryption 활성 상태를 보고하지만 provider key custody/customer key control은 미확인이다. PostgreSQL은 `local-path` PVC에 저장되고 backup/restore와 HA는 검증이 필요하다.
- 앱 차트 계약: image/tag, namespace, ARG_DATABASE_URL Secret, LiteLLM/Langfuse 선택 adapter endpoint, OTLP 설정, readiness, Eval Job 권한·resource limits, ingress는 사용자가 명시적으로 선택할 때만 켠다.
- Zadara native built-in `gp2` Volume Type API는 encryption 활성 상태를 보고하지만 EC2-compatible per-volume `Encrypted` 필드는 `false`를 반환한다. provider-managed key custody 및 고객별 key control은 검증되지 않았다. K3s Secret encryption은 확인·활성화했으며 PVC는 전용 block volume 위 `local-path`로 검증했다. DB backup/restore와 장애 후 복구는 미검증이라 배포된 DB를 백업된 DB 또는 production-ready로 간주하지 않는다.
- 완료 기준: 개발자가 준비한 로컬 K8s context에 one-command workload 설치, app/DB readiness, 재설치 idempotency. Zadara에서 PostgreSQL readiness·30 GiB PVC와 재기동 후 연결은 확인했지만 external backup/restore rehearsal·장애복구·teardown·제품 E2E는 별도 검증한다. cluster 생성과 앱 설치의 책임·명령은 분리한다.

### P8. Local E2E와 공개 준비 문서 (1일)
- 하나의 핵심 conformance suite를 Local과 Zadara에 같은 test set으로 실행한다: 설치 → project/dataset 등록과 승인 → base/head 평가 → 비교 → release decision → Web 확인 → 미승인 상태 `not_ready` 차단과 승인된 enforce fail이 CI 상태를 차단하는지 검증한다. 실행 기록에는 commit과 image digest를 남긴다. 로컬 Kubernetes에서 외부 DB/관측 계정 없이 핵심 기능이 동작해야 한다. 외부 모델 endpoint 없이 동작한다고 주장하려면 로컬 추론 모델로 평가까지 별도 검증한다.
- Zadara E2E: 동일한 핵심 흐름, 동일 앱 이미지 tag, PostgreSQL PVC 재시작 후 보존, 재설치/업그레이드, 삭제를 기록한다. 이 검증 전에는 클라우드 동등성이나 운영 지원을 완료로 표시하지 않는다.
- 합성 fixture와 승인된 실제 ARG 데이터셋을 구분한다. 승인 전 fixture pass는 release 준비 완료를 뜻하지 않는다.
- ARG source license를 확정하고 LICENSE·NOTICE·SBOM·dependency/license scan을 준비한다. 공개 기준일의 upstream LICENSE 기준 LiteLLM core는 MIT(Enterprise 경로 별도), Langfuse core는 MIT(`ee/` 경로 별도), DeepEval은 Apache-2.0, Grafana 기본 프로젝트 license는 AGPL-3.0-only다. [LiteLLM](https://github.com/BerriAI/litellm/blob/main/LICENSE), [Langfuse core](https://github.com/langfuse/langfuse/blob/main/LICENSE)/[EE](https://github.com/langfuse/langfuse/blob/main/ee/LICENSE), [DeepEval](https://github.com/confident-ai/deepeval/blob/main/LICENSE.md), [Grafana](https://github.com/grafana/grafana/blob/main/LICENSING.md). 이 정보는 main branch 기준 출발점이며, 실제 고정 tag/image/chart 및 하위 의존성별 판정을 배포 시 다시 기록한다. Langfuse `ee/` 및 LiteLLM Enterprise 전용 경로는 기본 배포물에서 제외한다. DCO/CLA 및 upstream 상표 사용 정책을 정하고 SECURITY.md·CONTRIBUTING.md·설치/복구 Runbook과 개발 작업 이력을 실제 구현에 맞춘다.
- 완료 기준: 전체 테스트, migrations, Kubernetes E2E, CI gate, 로그 비밀값 검사, Local Kubernetes clean install이 통과하고 Zadara 결과는 별도 evidence로 기록된다.

## 5. 일정(추정, 순서대로)
P1(1.5일) → P2(1일) → P3(2일) → P4(1.5일) → P5(1일) → P6(1.5일) → P7(1일) → P8(1일), 총 약 **10.5 개발일**의 초기 추정이다. 현재 tracked repo에 제품 구현이 없으므로 제품 저장소 확인 뒤 재산정한다. 승인 데이터셋·threshold, 라이선스 권리 확인, 완전 오프라인/다중 OS 검증, Zadara quota·네트워크, backup/restore는 자동 포함되지 않으며 별도 evidence가 필요하다.

## 6. 검증(끝났는지 확인하는 방법)
1. 기존 테스트와 추가 API/Web 테스트가 통과하고 PostgreSQL migration up/down이 확인된다.
2. CI release마다 DeepEval이 필수 실행되고 실행 오류·잘못된 결과·enforce 정책 위반 및 승인 전 `not_ready` 상태가 release status의 준비 완료를 차단한다.
3. API에서 프로젝트 권한 거부가 403이고 모든 쓰기 작업이 audit_log에 남는다.
4. 개발자가 준비한 로컬 Kubernetes에서 설치부터 Web/API/DB E2E까지 재현된다. Zadara 배포는 node, 암호화 PVC, API, DB, 재배포, backup/restore, teardown 결과를 따로 기록한다.
5. /metrics와 OTLP가 구성된 receiver에 도착하고 로그·span에 prompt/response 본문과 secret이 없다.
6. GitHub 변경에는 .env, .arg, kubeconfig, DB dump, 개인 자료가 없고 배포 이력·비밀값 탐지를 확인한다.
7. release 기준에 지원 target/검증 상태, 동일 conformance 결과와 image digest, ARG LICENSE·NOTICE·SBOM·제3자 라이선스 검토가 포함된다.

## 7. 위험과 한계
- 승인 데이터셋과 보정 threshold가 없으면 ARG 품질 기준이 검증되지 않았으므로 release는 `not_ready`다. DeepEval fixture 실행만으로 release 준비 완료를 주장할 수 없다.
- ARG의 오픈소스 라이선스가 모델 제공자 약관, 모델 가중치 라이선스, 제3자 SaaS 요금/조건까지 허가하지는 않는다. Local ARG app에는 클라우드 계정이 필수는 아니지만 원격 모델 호출을 설정하면 해당 API key·네트워크 egress·비용이 생긴다. 네트워크 없이 쓰려면 local inference와 필요한 이미지/모델을 준비해 별도 검증해야 한다.
- LiteLLM/Langfuse의 기능을 쓸 때는 허용된 SDK/API와 각 라이선스를 따른다. upstream source 일부를 복사하거나 자체 UI/DB로 바꾸려면 별도 라이선스·호환성 검토가 필요하다.
- LiteLLM Proxy와 Langfuse self-host backend를 선택하면 각각의 DB·캐시·object storage 운영 책임이 추가된다. 이 저장소를 ARG DB와 직접 공유하거나 직접 쿼리하지 않는다.
- LGTM 전체를 기본 설치에 포함하지 않는다. 선택 번들에는 Grafana 기본 라이선스가 AGPL-3.0-only로 표기되어 있으므로, 정확한 배포물·변경·제공 방식의 의무를 확인하고 별도 라이선스 고지를 포함해야 한다. permissive-only 배포가 요구되면 해당 번들을 기본 배포에서 제외하고 고객 소유 Grafana 연동을 제공한다. 고객 collector가 없으면 telemetry를 외부에서 조회할 모니터링 UI는 없다.
- Zadara single-node는 한 VM 장애가 전체 앱·DB에 영향을 주는 개발·검증용 구성이다. Kubernetes PVC는 backup이 아니며 외부 장애영역에 restore 검증이 필요하다. v0.1은 HA/production support를 주장하지 않는다.
- Git history reset은 credential을 폐기하지 않는다. 비밀값이 예전 commit에 포함된 사실이 확인되면 해당 비밀의 권한/교체 절차를 별도로 수행해야 한다.

## 8. 실행 가능성 판단 (2026-10-25)
- 이 문서는 구현 계획이다. GitHub에는 README, 이 기획서, GHCR 게시 가이드가 있다. 제품 ARG Web/API, ARG DB schema/migrations, OCI image, Kubernetes chart/manifests, installer, 승인된 품질 threshold, 공개 라이선스 선택 및 실행 코드는 포함하지 않는다.
- 반영한 제품 경계는 ARG Web / ARG API / ARG DB / Monitoring 네 가지다. 자체 프론트엔드는 ARG Web이며 LiteLLM·Langfuse·DeepEval의 필요한 기능은 ARG API가 adapter/SDK/API로 소비한다. 기본 배포에서 upstream backend 세 개를 상시 서비스로 요구하지 않는다.
- DB 기본값은 자체 PostgreSQL이다. DeepEval은 CI 필수 gate이자 필요 시 일회성 실행 Job이며 자체 DB가 없다. 고객 소유 관측 시스템 연동을 우선하고 자체 Grafana + Alloy + Prometheus + Loki + Tempo는 선택 프로파일이다. Mimir는 규모 요구가 있을 때만 고려한다.
- 제품 구현을 시작하면 실제 제품 저장소의 branch·dependency lock·테스트를 먼저 확인하고 P1부터 수행한다. 배포 기준은 개발자가 준비한 로컬 Kubernetes와 Zadara K3s 모두 동일 Kubernetes workload 계약이다. 데이터 승인과 품질 threshold는 사람의 명시적 승인으로 확정하며, 그 전까지 release는 `not_ready`로 통과하지 않는다.
- Zadara가 첫 클라우드 인프라 제공자이며 직접 CLI와 1-node K3s는 개발·검증용이다. Local Kubernetes/Zadara 핵심 기능 동등성은 별도 E2E로 입증해야 한다. AWS/GCP는 후속 adapter이며 아직 지원 완료가 아니다. 운영용 HA 구성은 별도 설계와 장애·백업 복구 검증 전까지 지원 대상으로 표시하지 않는다.
- 오픈소스 상업 사용은 ARG 라이선스를 명시하고 각 배포물의 의무를 충족해야 한다. 이 계획은 법률 검토나 공개 라이선스 선택이 끝났다는 증거가 아니다. “로컬·클라우드 100% 지원”은 지원 OS·외부 모델 필요성·E2E 결과가 명시되기 전에는 보장하지 않는다.
- 2026-10-25 실제 Zadara 상태: Ubuntu 22.04 K3s `v1.35.9+k3s1` 단일 노드와 운영자 bastion을 실행하고, SSH TCP 443 및 bastion 한정 API TCP 6443을 확인했다. `arg-data`에 PostgreSQL 17.11, `arg` database, `arg_app` 계정, 30 GiB PVC를 배포했다. 서비스는 `arg-postgres.arg-data.svc.cluster.local:5432` ClusterIP이고 외부 5432 ingress는 없다. `arg-db-credentials` Kubernetes Secret, SCRAM 인증, K3s Secret encryption, NetworkPolicy를 적용했으며 Kubernetes Job에서 `arg_app`의 연결과 `SELECT`를 검증했다. 개발자 로컬 접속은 bastion SSH tunnel과 `kubectl port-forward`를 사용하고 비밀번호는 로컬 `.arg/zadara/developer-db.env` (mode 0600)에만 둔다.
- 동일 날짜 Upstage `solar-mini4` API 연결을 Zadara 파드에서 HTTP 200으로 확인하고 key를 `arg-system/upstage-api-key` Secret에 저장했다. 실제 ARG API 연동은 아직 없다. 80 GiB 데이터 volume의 `local-path` mount는 확인했으며, provider native `gp2` Volume Type encryption은 활성으로 보고되나 EC2-compatible `Encrypted` 값과 불일치하고 key custody는 미확인이다. PostgreSQL image는 서명/digest를 확인했지만 linux/amd64 scan에서 3 High CVE가 남아 있다. DB backup/restore, HA, product schema/migrations, Web/API, DeepEval release gate, Grafana/telemetry는 아직 배포·검증하지 않았다. 따라서 DB 연결 가능은 확인됐지만 recovery/production readiness로 간주하지 않는다.
