# 개발 기록 (2026-10-25, 브랜치 feat/product-impl)

각 단계가 무엇을 했고 왜 했는지, 무엇을 확인했고 무엇을 확인하지 못했는지 적는다. 계획서: [arg-product-impl-plan-1025.md](../arg-product-impl-plan-1025.md).
모든 모델 호출이 필요한 평가 결과(라벨·점수)는 Claude 가 만든 **임시** 값이며 사람 확인 전이다. 이 기록의 시험 결과는 한 대의 Windows PC(Docker Desktop, Python 3.12.4)에서 얻은 것이다.

| 단계 | 한 일 | 이유 | 확인한 것 | 확인하지 못한 것 |
|---|---|---|---|---|
| 기반 | 기존 ARG CLI·평가·비교기·PWA 를 이 저장소로 이전, 의존성 고정(`requirements.lock`) | 작업 저장소를 이곳으로 옮기라는 지시 | 기존 시험 24개 + 프론트 10개 통과 | — |
| P2 정책 게이트 | `arg gate`, `policies/default.yaml`, pass/warn/fail/not_ready, 종료 코드 | 승인 전 점수만으로 release 가 통과되면 안 됨 | `tests/test_policy.py` 11개 | 기본 threshold 값의 타당성(승인 전 기본값일 뿐) |
| P1 DB | ARG 소유 PostgreSQL 18 스키마 9개 테이블, Alembic | API·승인·감사 기록의 저장소 | 실제 PG18 에서 up/down 왕복, 모델↔마이그레이션 차이 없음 | 운영 규모·성능 |
| P3 API | FastAPI, RBAC(viewer<evaluator<approver<admin), 승인은 DB 가 원본, override 규칙, 감사 로그, 사람 검토 큐, upstream 어댑터 경계 | 브라우저는 API 만 호출, upstream 키 비노출 | SQLite·PG 양쪽 API 시험, AST 경계 시험 | OIDC(미구현), LiteLLM·Langfuse 실제 호출 |
| P4 실행기 | LocalExecutor, KubernetesExecutor(잠긴 Job 매니페스트), `job_entry`(데이터셋 지문 검증·결과 업로드), 결과 없이 종료/시간 초과 정리·재시도 | 평가는 일회성 Job, DB 에 직접 접근하지 않음 | 매니페스트·호출 형태·로컬 프로세스 시험 | **실제 Kubernetes 에서 Job 실행(클러스터 없음)** |
| P5 계측 | `/metrics`, JSON 로그, OTLP trace, 본문·비밀값 미포함 시험 | 운영 가시성, 민감정보 유출 방지 | `tests/api/test_telemetry.py` 7개(라벨 cardinality, 토큰·쿼리 문자열 부재) | 실제 OTLP collector 수신 |
| P6 Web | API 모드(`VITE_ARG_API_URL`), 결정 배지, 승인·실행·검토 큐 화면, 서비스 워커가 API 경로를 가로채지 않음 | 정적 데모에서 실제 API 연결로 | vitest 15개, 실제 API 에 연결해 브라우저에서 결정·지표·케이스 표시와 콘솔 오류 없음 확인 | OIDC 로그인, Lighthouse 재측정 |
| P7 컨테이너 | api/eval/web 이미지(비루트), Helm 값 계약, 백업·복구 확인 스크립트(처음에 만든 Docker Compose 는 계획서 갱신(Kubernetes 만 배포 기준)에 맞춰 제거) | 같은 코드를 컨테이너로 재현 가능하게 | 이미지 빌드, uid 10001 확인, 단일 컨테이너(PostgreSQL 17.11 = Zadara 와 같은 버전)에 대한 E2E 20/20, pytest 101개도 PG 17 에서 통과, 백업→임시 DB 복원→행 수 일치 | 이미지 취약점 스캔·서명, 차트 템플릿(타 저장소), 실제 Kubernetes 설치, Zadara 배포 |
| P8 E2E·문서 | `scripts/e2e.py`, `arg.yml` 에 `arg gate` 연결(PR 코멘트는 `--allow-not-ready`, 차단은 별도 `release-gate` job), 보안·기여·런북·라이선스 문서 | 공개 준비 | 위 E2E, 비밀값 검사 | GitHub Actions 실제 실행(PR 이후 확인) |

## 발견해서 고친 것
- alembic 의 `fileConfig` 가 같은 프로세스의 ARG 로거를 꺼서 마이그레이션 뒤 API 로그가 사라질 수 있었다 → `disable_existing_loggers=False`.
- `pyproject.toml` 의 패키지 목록에 `arg.adapters` 와 OpenTelemetry 의존성이 빠져 있었다 → 추가.
- 예전 fixture 에는 `safety` 지표가 없어 기본 정책이 정책대로 `fail`(필수 지표 누락)을 냈다. E2E 는 fixture 에 safety=1.0 요약을 붙여 쓴다. 기본 정책의 동작 자체는 옳다.
- CI 워크플로가 `arg gate` 를 쓰려면 pyyaml 이 필요하다 → 워크플로에 고정 버전 설치 추가.

## 알려진 한계 (사람 결정 또는 후속 필요)
- license 미선정(LICENSE 파일 없음). SBOM·라이선스 스캔 미실시 → `docs/license-notes.md`.
- 정책 threshold 와 데이터셋은 아직 사람 승인 전이므로 기본은 `not_ready`(차단)이다.
- 평가 라벨·점수는 Claude 임시 판단이며 사람 검토 대기(198건 저신뢰 사례 등)가 남아 있다.
- 단일 노드 non-HA 전제. Zadara·Helm 차트·실제 Kubernetes Job 은 인프라 쪽 협의와 환경이 필요하다.

## 계획서 갱신(2026-10-25, main)에 맞춘 조정
이 브랜치를 만드는 동안 main 의 계획서가 바뀌었다: Docker Compose 는 배포 기준에서 제외되고 Kubernetes 만 배포 경로이며, Zadara 의 ARG PostgreSQL 은 17.11 이다.
- 처음 만든 Docker Compose(`deploy/local/`)는 **삭제**했다. 토큰 생성 스크립트는 `scripts/make_dev_tokens.py` 로 옮겼다. 백업·복구 스크립트는 `ARG_PG_EXEC`(docker exec 또는 kubectl exec 접두어)로 실행 대상을 받는다.
- 시험을 PostgreSQL 17.11 에서 다시 돌렸다(pytest 101개, 단일 컨테이너 API 에 대한 `scripts/e2e.py` 20/20, 백업→임시 DB 복원 일치).
- 계획서는 평가 실행을 Kubernetes Job 으로만 두므로 LocalExecutor 는 배포 경로가 아니라 시험·개발 보조로 남겼다(기본 실행기 `noop`, 제품 경로 `k8s`). 제거 여부는 사람이 정한다.
- 개발자 로컬 Kubernetes 에서의 설치·E2E 는 chart 가 없어 하지 못했다(**미확인**).
