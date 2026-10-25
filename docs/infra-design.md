# 인프라 설계 (Kubernetes 기준, v0.1)

이 문서는 팀 인프라 자료(Drive 폴더 "인프라 현황" 시트, 아키텍처 그림, `docs/server-access.md`, `docs/database-access.md`, `docs/ghcr-publishing.md`)와 이 저장소의 구현을 연결한다. 시트의 자격증명 값과 실제 주소는 이 문서에 옮기지 않는다.
각 항목은 **구현됨**(코드·차트·시험이 있고 한 대의 PC에서 확인), **설계만**(문서·값 계약뿐), **미확인**(환경이 없어 검증하지 못함)으로 표시한다. 지원 상태는 아직 모두 `Planned`~`Preview`이며 `Validated`는 없다.

## 1. 구성도

```
브라우저 ──► (선택) Ingress ──► arg-web (nginx, 8080)
                          └──► arg-api (FastAPI, 8000) ──► ARG PostgreSQL (arg-data, 5432, ClusterIP)
                                   │  └─ /metrics(내부 scrape), OTLP(선택)
                                   └──► kube-apiserver ──► 평가 Job (arg-eval) ──► arg-api (결과 업로드)
                                                                         └──► (선택) LiteLLM/Langfuse/모델 API (443)
```
네임스페이스: `arg-app`(API·Web·마이그레이션·백업), `arg-data`(인프라가 배포한 PostgreSQL 17.11), `arg-eval`(일회성 Job). 차트는 PostgreSQL 을 설치하지 않는다.

## 2. 배포 단위 — Helm 차트 `deploy/helm/arg` (설계 + 렌더링 시험, 클러스터 설치는 **미확인**)
| 항목 | 내용 | 근거 |
|---|---|---|
| 이미지 | api / web / eval-runner. **digest 가 없으면 렌더링이 실패**(로컬 `allowTag` 예외) | `tests/test_helm_chart.py` |
| 보안 | 비루트(uid 10001), seccomp RuntimeDefault, 읽기 전용 루트, capabilities drop ALL, 리소스 requests/limits | 위 시험 |
| 마이그레이션 | `alembic upgrade head` 를 Helm pre-install/pre-upgrade hook Job 으로 실행, API 시작 시 자동 실행 없음 | 위 시험 |
| 평가 Job RBAC | `arg-eval` 네임스페이스의 `batch/jobs` create/get/list/delete 만. ClusterRole 없음, Job SA 토큰 미마운트 | 위 시험 |
| 네트워크 | 기본 거부 + API→DB 5432, DNS, kube-apiserver(IP 지정 시), 선택 upstream 443(사설 대역 제외). Job 네임스페이스는 DB 로 나갈 수 없음 | 위 시험(렌더링만; 실제 차단 동작은 CNI 에서 **미확인**) |
| 노출 | Ingress 는 기본 꺼짐, `/metrics` 경로는 만들지 않음 | 위 시험 |
| 모니터링 | `/metrics` 내부 scrape, ServiceMonitor 는 CRD 가 있을 때만 | 렌더링 |
| 값 | `values.yaml`(기본), `values-zadara.yaml`, `values-local.yaml` | `helm lint`, `helm template` |

## 3. 데이터베이스
- **연결 문자열**: 인프라 Secret `arg-data/arg-db-credentials` 의 URL 은 `postgresql://` 형식이다. 이 저장소에서 **버그를 고쳤다**: 이전에는 `postgresql+psycopg://` 만 받아, 그 URL 을 그대로 쓰면 설치되지 않은 psycopg2 를 찾다 실패했다. 이제 `arg.db.session.normalize_url` 이 변환한다(`tests/test_db_url.py`).
- **Secret 은 네임스페이스 경계를 넘지 못한다**: `arg-db-credentials` 는 `arg-data` 에 있으므로 `arg-app` 의 API·마이그레이션·백업이 직접 참조할 수 없다. 운영자가 `arg-app` 에 `arg-db`(키 `url`)를 만들어야 한다(복사 절차는 비밀값을 셸 기록·Git 에 남기지 않는 방식으로, 인프라와 정한다). 그때까지 설치는 **미확인**.
- **백업**: 차트의 CronJob(`pg_dump --format=custom`, 보관일 설정)과 복구 리허설 Job 을 설계했고, 스크립트를 PostgreSQL 17 컨테이너에서 실제로 실행해 "백업 → 임시 DB 복원 → 9개 테이블 행 수 일치"를 확인했다(구현됨). **한계**: 기본 백업 PVC 는 DB 와 같은 노드 디스크(`local-path`)라 노드·디스크 장애를 막지 못한다. 장애영역이 다른 백업 대상(S3 호환 객체 저장소 등)과 보관·암호화 정책은 **인프라 결정 사항**이다. 복구 리허설에는 `arg_app` 에 임시 DB 생성 권한이 필요하다(확인 필요).
- **TLS**: 시트 기준 PostgreSQL 클라이언트 TLS 는 미구성(`sslmode=disable`)이다. 설계: 비공개 VPC·ClusterIP·NetworkPolicy 경계를 1단계로 두고, 서버 인증서와 `sslmode=verify-full` 로 올리는 것을 2단계로 둔다(인프라 작업, **설계만**).
- **마이그레이션 운영**: 이전 버전 호환(expand → migrate → contract)을 지키는 마이그레이션만 허용한다는 규칙은 아직 문서화만 되어 있고 자동 검사는 없다(**설계만**).

## 4. 이미지·릴리스 — `.github/workflows/publish-images.yml`, `Makefile`
- 태그(`v*`) 또는 수동 실행에서만 GHCR 에 게시한다. 게시 전에 `make release-gate`(시험·프론트 빌드·차트 lint·fixture `arg gate` 보고)가 통과해야 한다.
- 게시 결과는 `이미지@sha256:digest` 로 요약에 남기며 배포는 이 digest 를 쓴다(`docs/ghcr-publishing.md` 규칙).
- **미확인**: 워크플로를 GitHub 에서 실행해 본 적 없음, 이 PC 에 `make` 가 없어 Makefile 은 실행하지 못함(각 단계는 따로 실행해 확인), GHCR 패키지 권한·가시성 설정.
- **한계**: 승인된 데이터셋·threshold 가 없어 `release-gate` 에 품질 승인은 포함되지 않는다. 합성 fixture 통과는 품질 승인이 아니다.
- 이미지 취약점: 시트 기준 PostgreSQL 이미지에 High CVE 3건이 있다. ARG 이미지는 스캔하지 않았다(**미확인**).

## 5. 관측
- 구현됨: `/metrics`, JSON 로그, OTLP trace (`docs/runbook.md`, `deploy/monitoring/`). 시트의 선택 번들(Grafana·Alloy·Prometheus·Loki·Tempo)은 인프라 소관이며 ARG 는 표준 형식만 낸다.
- **미확인**: 실제 collector·Grafana 에서의 수집, 알림 수신자.

## 6. 남은 인프라 작업과 담당 제안
| 작업 | 담당 | 비고 |
|---|---|---|
| `arg-app` 네임스페이스와 `arg-db`·`arg-api-tokens`·Job 토큰 Secret 생성 절차 | 인프라 | 값은 Git·문서 밖 |
| `arg-eval` 네임스페이스 생성, K3s NetworkPolicy 동작 확인, `dbPodLabels`·`kubeApiCidr` 실제 값 | 인프라 | 차트 값에 확인 필요로 표시 |
| 외부 장애영역 백업 대상, 보관·암호화, 복구 리허설 실행 | 인프라 | 차트는 PVC 백업까지 |
| DB TLS | 인프라 | 2단계 |
| ARG 이미지 GHCR 게시와 digest 기록, 이미지 스캔·서명 | 인프라+개발 | 워크플로 준비됨 |
| Zadara 에 `helm install` 후 E2E(`scripts/e2e.py`) | 인프라+개발 | 클러스터 접근 필요(Bastion 키는 이 환경에 없음) |
| OIDC | 개발 | 현재 토큰 해시 파일 |
