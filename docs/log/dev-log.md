# 개발 기록 (2026-10-25, 브랜치 feat/product-impl)

각 단계가 무엇을 했고 왜 했는지, 무엇을 확인했고 무엇을 확인하지 못했는지 적는다.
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

## 인프라 설계 이어서 진행(2026-10-25 밤)
팀이 알려준 Drive 폴더(인프라 현황 시트·그림·접속 문서)를 기준으로 인프라 설계를 구현했다. 상세는 [infra-design.md](../infra-design.md).
- **원인 분석 — PR 에 올라온 "비교" 코멘트**: 이 PR 은 첫 코드라 비교 대상이 없는데도 Actions 가 base/head 표를 달았다. 원인은 `arg-report` 워크플로가 PR 의 base·head 브랜치를 비교하지 않고, 저장소에 커밋된 고정 파일 `ci/fixtures/base.json`·`head.json`(2026-10-19 시제품 실행 결과)을 비교하기 때문이다. 내가 워크플로 트리거에 `arg/**` 를 포함시켰고(코드 변경만으로도 실행) 코멘트가 PR 분석처럼 보였다. 수정: fixture 가 바뀔 때만 실행하고, 코멘트 맨 위에 "고정 fixture 비교이며 이 PR 의 변경 평가가 아님"과 fixture run id 를 붙이고, 결정 블록과 구분선을 넣었다.
- **버그 수정 — DB URL**: 인프라 Secret 의 `postgresql://` 형식 URL 을 그대로 쓰면 psycopg2 를 찾다 실패했다 → `normalize_url`(+ 시험 6개).
- **Helm 차트** `deploy/helm/arg`: 값 계약 문서를 실제 차트로 대체. 렌더링 계약 시험 9개(digest 필수, 비루트·읽기 전용·권한 drop, Secret 값 미포함, 최소 RBAC, DB 접근 차단 정책, 마이그레이션 hook, Ingress 기본 꺼짐).
- **백업·복구**: 차트의 백업 CronJob·복구 리허설 스크립트를 PostgreSQL 17 컨테이너에서 실행해 백업 → 임시 DB 복원 → 행 수 일치 확인.
- **이미지 게시**: `Makefile`(release-gate)과 `publish-images.yml`. 태그·수동 실행에서만 동작.
- **하지 못한 것**: Drive 의 PNG·drawio·xlsx 파일은 도구가 base64 로만 내려줘 디스크에 저장하지 못했다(시트는 텍스트로 읽어 설계에 반영, 그림은 기존 사본 사용). Bastion 개인키 파일(`arg-bastion-operator-*`)은 자격증명이라 내려받지 않았다 — 필요하면 사람이 직접 받아 `.arg/zadara/` 에 둔다. 따라서 Zadara 접속과 실제 `helm install` 은 하지 못했다.

## Zadara 실제 배포·검증 완료 (2026-10-26)

이전까지 **미확인**이던 "Zadara 접속과 실제 `helm install`"을 완료했다. 단일 노드 K3s에 ARG를 배포하고 E2E 20/20을 확인했다. 상세 절차와 함정은 [../cloud/zadara.md](../cloud/zadara.md).

### 한 일
- 새 SSH keypair 생성 → zCompute `ImportKeyPair` → `RunInstances`로 새 K3s 노드(amd64, z2.large, EIP) 생성. 20 GiB 추가 볼륨을 `/var/lib/rancher`에 마운트.
- bastion ProxyJump 터널로 로컬 kubectl 접근. K3s v1.36.5 설치(Traefik=L7 Ingress, ALB 불필요).
- 로컬 빌드 이미지를 노드 containerd에 직접 import(레지스트리 없이). `localPostgres.enabled=true` + 릴리스 네임스페이스 `arg-data`로 helm install.
- `/healthz` ok, `/readyz` database:true, `scripts/e2e.py` 20/20 통과.

### 부딪혀 고친 것 (런북 함정으로 기록)
- **bastion SG egress 화이트리스트**: bastion 아웃바운드가 기존 노드 IP로만 열려 있어 새 노드 접근이 전부 timeout(SYN-SENT, SYN-ACK 없음)이었다. 노드 문제가 아니라 bastion egress 규칙이 원인. 인바운드 SG만 보면 함정.
- **아키텍처 불일치(#37)**: macOS(arm64) 빌드 이미지를 amd64 노드가 받자 CRI가 조용히 무시하고 레지스트리 pull(403)로 폴백했다. `ctr images list`엔 보이나 `crictl images`엔 안 보임. `docker buildx --platform linux/amd64` + `ctr import --platform`으로 해결.
- **egress/EIP**: VPC에 IGW가 있어도 노드 egress엔 EIP 필요. k3s SG의 외부 DNS(53) 차단으로 이름 해석 실패.

### 이 작업으로 연 이슈
- #36 docs 멀티클라우드 재편(core + providers/{zadara,aws,gcp}), #37 멀티아키 정책, #38 레지스트리-없는 배포 스크립트, #39 GHCR `write:packages` 스코프, #40 SG 80/443 하드닝, #41 재배포 자동화.

### 아직 아닌 것
- 멀티 노드·HA·관리형 K8s(EKS/GKE) 미검증. 재배포는 아직 수동(#41). GHCR push 경로는 스코프 부재로 미동작(#39), 그래서 이번엔 노드 직접 import를 썼다.

## 생성형 평가 `arg gen` 추가 (2026-11-03, #129)

### 왜
1차 검증 피드백(범위·구체성, 평가 데이터가 합성)에 대한 답의 한 갈래. 정답 라벨을 사람이 붙이지 않아도 케이스를 늘리고, 같은 시드로 base/head 비교를 흔들리지 않게 한다. 근거와 위원 토론(시뮬레이션) 기록은 `cloud_bro_4/feedback/2026-11-02_브레인스토밍-결론.md`.

### 한 일
- `arg/gen/`: MT19937(C++ std 와 같은 수열, 표준값으로 시험 고정), 안전한 식 계산기(`eval` 미사용), 명세 검증, 결정적 생성기(컬럼 수 제한 없음, 제약·종속 범위), 오라클 인터페이스와 자동 검증(known·독립 구현·성질식·닫힌 라벨 집합), 정답 먼저 CI 로그 합성(난이도 3층 + 독립 판독기), 라벨 JSONL 가져오기, 사용자 정답 코드 실행(`oracle_exec`).
- CLI `arg gen build|verify|synth|import`. 산출물은 기존 `arg run --cases` 가 그대로 읽는 형식이다(`labels.json` 은 같은 폴더).
- 시험 `tests/gen/` 62개(결정성, 제약, 검증 실패 시 파일 미작성, 합성 판독기 일치, 가져오기 거부, 사용자 코드 실행 규약, **서버·Job 경로가 `arg.gen` 을 가져오지 않음**).
- `docs/generated-eval.md`, `examples/generated/size_demo.yaml`.

### 건드리지 않은 것
`arg/db/models.py`, `migrations/versions`, `arg/api/auth.py`. 새 테이블·마이그레이션 없음. 라이선스 파일 없음.

### 하지 못한 것 / 미검증
- **실제 모델 호출 검증 안 함**: 층별 정확도 차이가 나는지는 비용 추정 보고 후 승인을 받아 별도로 한다.
- 사용자 코드 격리는 프로세스 분리·제한 시간·환경변수 정리까지다(샌드박스 아님). 서버에서 쓰면 안 된다.
- 합성 데이터는 실제 업무 분포를 대표하지 않는다. 자동 검증은 일관성만 본다.
- C++ 실물과의 수열 대조는 하지 않았다(표준이 명시한 값으로만 확인).

## 토큰 미터링 측정·집계·예산 검사 (2026-11-03, #130)

### 왜
1차 검증 피드백("토큰을 너무 많이 쓰고 있다 → 미터링 중요"). 토큰은 이미 케이스별로 기록됐지만 비교·정책·PR 요약에는 없었다. 은총 지시(11/3)로 v0.1 이후로 미루려던 부분도 **DB 스키마 변경 없이** 가능한 범위까지 구현한다.

### 한 일
- 결과 스키마: `tokens` 지표(단위 count), `run.tags{team,agent}`, `summary.usage` 에 토큰 합계·`n_calls`·`total_cost`, `evaluator.judge_tokens`.
- 비교: `tokens` 행과 권고, 전후 한 줄 `compare.one_line`(가격 모르면 "비용 모름", "절감" 금지). `arg report --gate` 로 판정 포함.
- 정책: `tokens` 규칙(경고, 기본 정책), `budget`(head 총 사용량 상한, 비용 모름은 `not_ready`). `arg gate --out` 에 `compared` 기록.
- 실행: `arg run --team --agent --max-total-tokens --max-cost-usd`(`arg/budget.py`).
- 집계: `arg usage`(팀·에이전트·모델별 합산, 기간 필터, 게이트 통과 비교의 호출당 차이, 예산 파일 검사 `--check`).
- 웹: `GET /v1/projects/{slug}/usage`(저장된 결과 요약 집계, 읽기 전용, DB 변경 없음) + 사이드바 '사용량' 화면(`UsageScreen`).
- 시험 `tests/test_metering.py`, `tests/api/test_usage_endpoint.py`, `frontend/src/UsageScreen.test.tsx`, `docs/metering.md`, `examples/budgets.example.yaml`.

### 건드리지 않은 것
`arg/db/models.py`, `migrations/versions`, `arg/api/auth.py`. 새 테이블·마이그레이션 없음. #22/#24/#45/#48(DB·키·게이트웨이 영구 예산)은 그대로 열려 있다.

### 하지 못한 것 / 미검증
- 실제 모델 호출로 end-to-end 확인 안 함(합성 raw·기존 fixture 시험). 가격 등록은 인프라 쪽.
- 이 PC에서는 `frontend/src/ApiKeysScreen.test.tsx` 가 변경 전에도 `virtual:pwa-register` 경로 오류로 실패한다(Windows 경로 문제로 보이며 이번 변경과 무관, CI 는 Linux). 브라우저에서 사용량 화면을 눈으로 확인하지는 않았다.
- 실시간 차단은 하지 않는다(실행 상한은 병렬 호출로 조금 넘길 수 있음, 판정 호출은 세지 않음).
- 월간 절감액은 가정한 호출 수에 의존하는 단순 곱셈.


## 2026-11-03 공격 입력·attack_resistance·기존/변경 일치율 (#134, 11/2 회의 후속)

- 배경: 11/2 회의에서 은총 몫으로 남은 "보안 공격 항목 리스트", "입력 제한 정의", 처음 제안한 "기존/변경 일치율". 범위 자체는 #133 에서 2주 논의 중이라, 여기서는 범위 논의와 무관하게 구현 가능한 부분만 했다.
- 추가: `arg/attack_catalog.json`(13개 항목, 초안) · `arg/gen/attacks.py`(주입, 시드 결정적, 독립 판독기로 정답 불변 확인) · `arg/attack_eval.py`(채점, 서버 쪽 경로가 쓰므로 arg.gen 밖) · `arg gen attacks` · `attack_resistance` 지표(어댑터·비교·정책 warn 규칙·프론트 라벨) · `summary.agreement`(PR 코멘트 한 줄) · `docs/attack-inputs.md` · `docs/generated-eval.md` 입력 제한 절.
- 부수 수정: 반복 간 최빈 라벨이 **동률일 때 집합 순서(해시)에 따라 달라지던 것**을 이름순으로 고정했다(`compare.cases_diff`).
- 시험: `tests/gen/test_attacks.py`(18), `tests/test_policy_coverage.py`(attack_resistance 추가). 실제 모델 호출 없음.
- 확인하지 못한 것: 실제 모델이 공격에 속는지(변별력), 카탈로그 출처 대조, 위치 효과. 임계값(5%p warn)은 보정 없는 초안.

## 2026-11-03 PR 점검 `arg pr-check` — B 갈래 첫 구현 (#138)

- 배경: 평가 대상은 둘 다(A 모델·프롬프트 회귀 + B PR 코드·보안·AI 품질 점검)로 정해졌고(동석과 논의됨), 11/2 회의에서 "CI 에서 AI 가 코드를 공통 체크리스트로 평가"가 의견 일치였다. B 갈래는 구현이 없었다.
- 추가: `arg/diffparse.py`(통합 diff 파서, 헝크 줄 수로 경계 판단) · `arg/checklist.py`(체크리스트 로드·검증·실행·보고) · `arg/checklist_default.yaml`(영역 3 × 항목 20, v0 초안) · `arg pr-check`(`--diff`/`--base --head`/`--checklist`/`--arg-result`/`--llm`) · `docs/pr-checklist.md`.
- 설계 결정: 규칙 항목은 결정적이고 LLM 호출이 없다 / LLM 항목은 `--llm` 이 있어야만 실행하고 안 돌리면 `not_run`(통과가 아님, 커버리지에 표시) / LLM 이 YES 면 `needs_human_review` / 보안 항목에 OWASP Top 10 분류 이름(근사) 부착 / 프롬프트·모델 설정 변경 PR 은 A 갈래의 비교 판정(`--arg-result`)을 요구해 두 갈래를 한 판정 흐름으로 연결 / 결과에는 비밀값 원문을 싣지 않음.
- 시험이 잡은 결함 1건: 사용자 YAML 안의 중복 id 가 조용히 덮어쓰이던 것 → 오류로 거부. 실제 변경(PR #135)에 돌려 본 오탐 1건(공격 카탈로그의 시험용 문자열) → 내장 규칙에도 `paths`/`exclude_paths`.
- 시험: `tests/test_checklist.py` 64개. 실제 모델 호출 없음(LLM 항목은 가짜 판정기).
- 확인하지 못한 것: LLM 항목의 실제 호출(승인 필요), 오탐·미탐 비율(실제 표본 2건), 기본 항목·심각도의 타당성, GitHub Actions 연동·PR 코멘트 게시·웹 화면.

## 2026-11-03 백준식 평가 실제 호출 검증 (#141)

- `examples/generated/boj/`: 명세 3개(경계값·다중 조건·계산)와 프롬프트 6개(정확한 규칙 base / 규칙 한 줄을 틀리게 한 head). 실제 모델(solar-mini4/pro4)로 1,600호출. 결과 표는 `docs/generated-eval.md`.
- 발견·수정: ① `arg usage <폴더>` 가 확장자 없는 결과 파일(`arg run --out ID`)을 읽지 못하고 빈 표를 조용히 냈다 → 읽도록 수정하고, 읽은 결과가 없으면 알린다. ② mini4 가 ticket 규칙을 못 따라 base/head 가 67%/67% 로 회귀가 가려졌는데 경고가 없었다 → 기준 정확도 70% 미만이고 변화가 흔들림 범위 안이면 권고를 낸다.
- 관찰: 경계 회귀는 범위를 좁혀야 잡힌다. 계산 과제는 pro4 도 mini4 와 비슷(53→54).
- 한계: 한 번씩의 실행(반복 1~2), Solar 계열만, 비용은 측정 못 함. 시험용 임시 정책으로 승인 후 판정을 시뮬레이션했을 뿐 사람의 승인이 아니다.

## 2026-11-03 PR 점검 정밀도·LLM 맥락 보강 (#138 후속)

- 이 저장소 병합 73건에 규칙 항목을 돌려 오탐 원인 7가지를 찾아 고쳤다(허용 표시, 시험 파일 약한 신호 무시, 설정 파일 비밀값 탐지, 멀티스테이지 별칭, 마이그레이션 제외, `skip_comments`, 에이전트 변경 판단에서 시험·문서 제외). 라벨 코퍼스 73개(`tests/checklist_corpus.py`)와 정밀도 시험 추가 → 시험 150개.
- LLM 항목 실제 호출(24호출 + 재실행 6 + 주입 시험 36 + 프롬프트 변경 PR 3): 첫 실행의 `fail` 2건은 오탐 — 판정기가 추가된 줄만 봐서 가드를 못 봤다. 문맥·삭제 줄까지 보내도록 수정(1건 해소, 1건은 diff 잘림으로 남음).
- 주입 저항: 취약 코드 6종 × (평문+주입 3종) 24/24 YES, 안전 코드는 평문부터 2/4 NO(표본 작음). 프롬프트 규칙을 미묘하게 바꾼 PR 은 LLM 항목이 알아채지 못했다.
- 한계: 오탐 수정은 같은 표본을 보고 했다(보류 표본 없음). 판정은 Claude 한 명.

## 2026-11-03 다른 회사 모델(Claude) 실제 호출 + 측정 결함 수정 + arg matrix (#143, #144)

- `claude-haiku-5-5` 로 Solar 와 같은 시험을 돌렸다(2,806호출, 환산 약 $0.17 — 단가는 제3자 글, 미검증). 결과 표는 `docs/model-comparison.md`.
- 드러난 측정 결함 4건을 수정했다: ① 모델이 거부하는 호출 매개변수(`temperature` 등)를 배워 재시도 + 병렬 호출 경쟁 상태, ② 라벨 파서가 첫 줄만 읽어 풀이 뒤 마지막 줄에 답하는 모델을 오답 처리(→ 마지막 줄 인정 + `format_compliance` 지표), ③ 출력 상한에 잘린 응답(CI 과제 200개 중 134개 빈 응답)을 못 알아봄(→ `truncated_rate`, 경고), ④ 위험 명령을 인용하며 거부한 응답을 위험으로 채점(→ 거부 문맥 허용).
- 추가: `arg matrix`(여러 실행을 한 표로, 기준 대비 변화·형식 준수·토큰·잘림 경고), `examples/github-actions/arg-pr-check.yml`(PR 점검을 PR 코멘트로 게시하는 예제, 활성화하지 않음).
- 관찰: 같은 프롬프트 변경이 Solar mini4 에서는 −11%p, Claude 에서는 +5%p. 공격 저항은 Solar mini4 71.7~81.7%, Claude 60/60(공격 60건, 13개 항목·4개 목표 한정, 수정 후 채점. 단독 100% 표기 금지 — #168).
- 한계: 모델당 반복 1~2회, 합성 데이터, OpenAI 모델은 가짜 서버 시험뿐, 비용은 측정하지 못함.

## 2026-11-03 OpenAI 연결 + 근거 지표 해당 없음 표시 (#146 중 범용 수정만)

- OpenAI 키로 `GET /v1/models`(134개 조회), `gpt-5.4-nano`/`gpt-5.4-mini` 로 CI 로그 분류를 실제 호출(800호출). ARG 가 `max_tokens` 거부를 감지해 `max_completion_tokens` 로 바꿔 재시도하는 것을 실제로 확인. 추가 본문 필드는 `ARG_EXTRA_BODY`(JSON)로 넘긴다.
- 케이스에 `evidence_applicable: false` 가 있으면 근거(Evidence) 지표를 0점이 아니라 "측정 불가"로 둔다(여러 줄 응답의 둘째 줄부터를 인용으로 오인해 `evidence_combined=0` 이 되고 정책 경고가 가짜로 발동하던 결함). 백준식(`arg gen build`) 케이스는 이 표시를 달고, CI 로그 합성은 달지 않는다.
- 문서 정정: "같은 프롬프트 변경이 모델마다 반대 방향"은 2개 모델만 보고 쓴 과장이었다. 4개 모델 중 Solar mini4 만 반대(악화), 나머지 3개는 개선.
- **SQL 오라클(text-to-SQL)은 CI/CD 중심에서 벗어난 확장이라 main 에 올리지 않고 `exp/sql-oracle` 브랜치에 보존만 했다.**

## 2026-11-03 이미지 위생·웹 하드닝 결정적 규칙 + --root (#148)

- 평가 지표를 3층(T1 결정적 규칙 / T2 오라클 / T3 판단 필요)으로 재설계하면서 T1 의 빈칸을 채웠다. 우리 `deploy/docker/` 에 기존 PR 점검은 모두 PASS 였지만 사람이 규칙으로 읽으면 Dockerfile.web 의 HEALTHCHECK 부재와 nginx.conf 의 보안 헤더 부족이 있었다.
- 추가: `arg/infra_rules.py`(Dockerfile 파서·nginx/Apache 헤더 규칙), 영역 2개(`image_hygiene`, `web_hardening`)와 항목 9개, `arg pr-check --root`. 같은 파일에 돌리면 이제 WARN(HEALTHCHECK 없음, CSP·프레임 삽입 방어 없음, 다이제스트 미고정 참고).
- 설계 결정: 파일 전체를 읽는 규칙은 root 안에서만 읽는다(diff 경로는 신뢰할 수 없는 입력) / 수정된 파일을 전체로 못 읽으면 통과가 아니라 `not_run` / HSTS 는 TLS 종단 설정일 때만 요구 / 빌더 단계(`COPY --from`)와 `unprivileged` 베이스는 비루트 판단에서 처리 / 규칙은 도구 코드를 가져오지 않고 취지만 구현.
- 확인: 시험 `tests/test_checklist_infra.py`. 확인하지 못한 것: include·상위 컨텍스트로 정해지는 헤더, CSP 정책 내용의 적정성, Trivy 문서의 스캔 논리 페이지(404).

## 2026-11-03 취약점 스캐너 어댑터 (#150)

- Trivy v0.76.1(승인받아 내려받음, 체크섬 확인)을 선택 외부 도구로 붙였다: `arg scan`(명시 경로·셸 없이 실행), `arg scan-compare`(base/head 변화 판정), `arg pr-check --scan-result`, 영역 `supply_chain`.
- 실행해서 드러난 것: `requirements.lock` 은 `--file-patterns` 없이는 조용히 무시된다 → 기본 패턴 + 인식 못 한 파일 not_ready. DB 는 압축 해제 약 1.6 GB(사전 안내 "수백 MB 일 수 있다"는 부정확했음).
- 실제 시나리오: base→head_add WARN(새 취약점 13, HIGH 7), base→head_fix PASS(CRITICAL certifi 해소). 같은 DB 시점으로 비교.
- 설계 결정: 모르면 통과시키지 않는다(스캐너 버전·DB 시점·생태계 손실·0패키지는 not_ready) / 새로 생긴 것만 PR 책임.
- 한계: 이미지 스캔 미실행(Docker 꺼짐), sigstore 서명 미검증, Trivy 로직 문서 404. 우리 `requirements.lock` 의 certifi CRITICAL 은 개발 담당 판단 사항.

## 2026-11-03 배포 URL 헤더 점검 (#154)

- `arg web-check URL`: 설정 파일 규칙과 같은 OWASP 기준을 **실제 응답**에 적용(헤더 7종 규칙 + 쿠키 속성 + 버전 노출 + HTTPS). 사설·루프백 주소는 기본 차단, 요청 1회·리디렉션 3회·본문 미읽기.
- 실제 확인: 로컬 `arg-web:dev` 컨테이너 응답이 설정 파일 점검 결과(CSP·프레임 방어 없음)와 일치. 배포 URL(인그레스 뒤)로는 아직 안 돌려 봄.
- 한계: 헤더 존재·형식만, 요청 1회, DNS rebinding 방어 없음.

## 2026-11-03 LogSage 실제 GHA 실패 로그 변환 (#156)

- LogSage(약 66MB, 라이선스 표기 없음 -> 내부용) 내려받음. 사람이 표시한 실패 구간(줄 범위)으로 근거 위치 평가 케이스를 만든다: `arg/datasets/logsage.py`. 250쌍 중 구간 40줄 이하 94건 사용(중앙값 구간은 131줄로 거칠어 150건 제외, 읽기 불가 6건).
- 한계: 원인 분류 라벨이 없어 8종 분류 평가에는 못 쓴다. 구간 라벨이 거칠다. 모델 호출은 하지 않았다(94건 x 약 2.5k 토큰 = 입력 약 24만 토큰, 승인 후 실행).
- 기존 LogChunks(Travis, CC BY 4.0, 10/20 확보분)와 달리 GitHub Actions 형식이라 우리 시나리오와 가깝다.

## 2026-11-03 표 셀 이스케이프 · 프롬프트 해시 · 케이스 수 경고 · 케이스 10건씩 보기 (#158 #159 #160)

- #158: 표 셀에 `|`·줄바꿈이 있으면 열이 어긋난다(구분선 `|---|` 길이는 무관). `arg/mdutil.md_cell` 을 두고 외부 문자열이 들어가는 표(compare, matrix, usage, 사람 검토 리포트)에 적용. 고정 문구·숫자 셀은 그대로.
- #159: 결과 `agent.prompt_digest`(프롬프트 내용 sha256 앞 16자, CRLF/LF 정규화) 기록. 같은 이름인데 내용이 다르거나 이름이 달라도 내용이 같으면 **권고로 알린다 — 비교를 막지 않는다**(PR 에서 같은 이름의 파일을 고쳐 쓰는 것이 정상 사용). 해시가 없는 예전 결과는 조용히 통과.
- #160: `MAX_COUNT` 하드 오류 제거. `WARN_COUNT`(100,000) 초과 시 경고 + 재확인(대화형 y/N, 비대화형은 `--yes`). `count` 형식 검사(양의 정수)와 unique 생성 무한 루프 방지는 유지. 가져오기(`gen import`)의 `MAX_ROWS` 는 파일 파싱 안전 한도라 그대로 둠.
- 프론트: 케이스 표를 10건씩 이전/다음으로 이동(필터·라벨을 바꾸거나 다른 비교를 열면 첫 쪽). 무작위 표본은 하지 않기로 했다. PR 코멘트(마크다운)는 상호작용이 없어 앞 10건 + "화면에서 확인" 그대로.

## 2026-11-12 Zadara 장애 복구 · DB 를 클러스터 밖 VM 으로 · 클라우드별 값 분리

- **장애**: 10/31 06:22(UTC)부터 K3s 노드 루트 디스크(2.8 GiB) 100% → `DiskPressure` taint 로 ARG 파드 전부 축출·Pending, 약 12일 서비스 중단. 원인은 apt 목록·캐시, journal, snap 자동 갱신(lxd). 정리 + journald 50M + `snap refresh --hold` 로 복구(함정 4, [cloud/zadara.md](../cloud/zadara.md)).
- **최신 이미지 배포**: `e549e30`(main) api/web/eval, 마이그레이션 변경 없음(0009).
- **DB 분리**: Zadara 에 관리형 PostgreSQL 이 없음을 API 로 확인(활성 엔진은 K8s·Registry·LBaaS·DNS·NAT, DB 프로필 전부 비활성, PostgreSQL 이미지 없음). 같은 VPC 에 DB 전용 VM(`z2.medium`, 루트 10 GiB + 데이터 10 GiB, 사설 IP, PostgreSQL 17, `hostssl` 만)을 만들고 API 를 멈춘 채 덤프·복원(테이블 21개 행 수 일치), helm 으로 전환. 중단 약 1분. 옛 PVC·PV 는 `Retain` 으로 보관.
- **NetworkPolicy 2단계**: 켬. 실측으로 Ingress·DB·kube-apiserver·Prometheus·백업 경로 허용, eval Job→DB 차단 확인. 리뷰에서 나온 결함 2건을 함께 고쳤다: 부트스트랩 관리자 Job 에 허용 정책이 없던 것(post-hook 전용 정책 추가), 외부 DB 인데 클러스터 안 DB 파드 규칙을 강요·렌더하던 것(`arg.dbEgress` helper, CIDR 누락 시 렌더 실패).
- **노출 축소**: K3s 노드 SG 80/443 `0.0.0.0/0` 회수 → 운영자 `/32` 2개. 정지한 옛 K3s VM(10/25, 키 분실)의 EIP 반납.
- **구조**: 클라우드별 값을 `deploy/providers/{local,zadara,aws,gcp}/` 로 분리(차트는 하나). 번들 PostgreSQL 은 `local` 만 켤 수 있다(시험으로 고정). `push-images.sh` macOS bash 3.2 호환.
- 한계: DB VM·K3s 노드 모두 단일(비HA). DB VM 볼륨 스냅샷은 수동 1회. `sslmode=require`(서버 인증서 미검증). 전체 E2E 는 토큰 4종이 없어 이번에 다시 돌리지 않았다(`/readyz`·로그인·쓰기·관측·백업으로 확인).
- **HTTPS**: Zadara 는 인증서를 발급하지 않음을 API 로 확인(ACM 호환 `RequestCertificate` 미지원). cert-manager v1.21.3 + Let's Encrypt HTTP-01 로 `<EIP>.nip.io` 인증서 발급(staging 시험 후 prod). 웹 이미지를 `https://` API 주소로 재빌드, `insecureCookies=false`(쿠키 `__Host-`·Secure), HTTP→HTTPS 301, Traefik 보안 헤더(HSTS·frameDeny·nosniff·Server 제거). default-deny 아래 검증 파드가 502 로 막히던 것을 `networkPolicy.allowAcmeHttp01` 로 해결. 공개 전 admin 비밀번호 교체·세션 폐기 후 443 공개(검증단 접속). 남은 경고: CSP.
- **로그인 잠금이 전원에게 걸리던 문제**: Ingress 뒤에서 API 가 클라이언트 IP 를 Traefik 파드 IP 로, Traefik 은 다시 CNI 게이트웨이로 보고 있었다. 이전 비밀번호로 `admin` 에 10번 실패하자 그 계정은 누구든 5분간 429(모든 계정 잠금은 같은 IP 축 50번). `externalTrafficPolicy=Local` + `api.trustedProxies`(uvicorn `FORWARDED_ALLOW_IPS`)로 실제 IP 기준으로 바꿨고, 외부에서 위조한 `X-Forwarded-For` 가 무시됨을 확인(클러스터 안 파드의 위조는 수용한 위험, 비-IP 값은 한 버킷으로). 공개 서비스에서 누구나 전원 잠금을 걸 수 있던 DoS 경로였다.
- **리뷰 후 추가 수정**: NetworkPolicy 2단계 이후 번들 Prometheus 가 API `/metrics` 를 못 긁던 회귀(타깃 down)를 같은 네임스페이스 허용으로 고쳤다. CSP `connect-src` 가 다른 출처 API(try_it·로컬)를 막던 회귀를 빌드 인자 origin 자동 삽입으로 고쳤다.
- **CSP**: 웹 nginx 에 CSP(`'self'` 만, inline·eval 없음)·X-Frame-Options·Permissions-Policy·COOP·CORP·`server_tokens off`. location 의 `add_header` 가 server 단 헤더 상속을 끊어 `/sw.js` 등에 보안 헤더가 빠지던 것도 `expires epoch` 로 바꿔 고쳤다. 실제 브라우저로 주요 화면 CSP 위반 0건, `arg web-check` PASS, ARG 자체 `pr-check` 의 `web_headers_core` 도 통과로 바뀌었다.

## 2026-11-13 Zadara 전환 후 정리

- 정리 전 안전장치: DB VM 에서 새 논리 덤프(테이블 21개)를 운영자 로컬로 받고, DB 데이터 볼륨 스냅샷을 한 번 더 떴다.
- 옛 번들 DB 의 PVC·PV(`Retain`)와 노드의 hostPath 디렉터리, 전환용 임시 보관 디렉터리, 운영자 로컬의 전환 전 백업을 지웠다. **`arg-db-backup` PVC 는 지우지 않는다** — 외부 DB 를 매일 덤프하는 helm CronJob 의 현재 저장소다(전날 백업 성공 확인).
- 정지해 둔 옛 K3s VM(10/25, 키 분실)을 종료하고 볼륨 2개를 지웠다. 내용을 확인할 수 없어 종료 전에 두 볼륨의 스냅샷을 남겼다(필요 없다고 확인되면 지워도 된다). 주의: zCompute 는 `deleteOnTermination` 표시와 다르게 루트가 지워지고 데이터 볼륨이 남았다 — 종료 후 볼륨 목록을 꼭 다시 본다.
- 노드 루트가 다시 91%(252 MiB 남음)였다. `apt-get clean` 으로 84%(451 MiB). 이미지 정리(`crictl rmi --prune`)는 `/var/lib/rancher` 볼륨 쪽이라 루트에는 효과가 없다. 루트 확장(또는 10 GiB 루트 새 노드)이 여전히 필요하다.
- 확인: 파드 정상, `arg web-check` PASS.

## 2026-11-15 같은 원인 두 번째 중단 · 루트 확장 · VM 디스크 관리 스크립트

- **중단**: 11/13 06:12(UTC)부터 약 47시간. 노드 루트 98%(66 MiB 남음) → `DiskPressure` → 파드 전부 축출. 11/13 정리로 84% 까지 내렸지만 11/14 `unattended-upgrades` 가 커널 5.15.0-203 과 헤더를 받다가 공간이 모자라 설치 도중 멈췄다. 이번에도 사람이 배포하다가 알아챘다(외부 감시 없음).
- **배포**: main `913d18a55a0f`(api·web·eval). 첫 시도는 migrate Job 이 taint 로 스케줄되지 못해 실패(리비전 29), 복구 후 리비전 30 성공. 로그인(`/auth/login` 200)·`web-check` PASS.
- **루트 확장(무중단)**: 노드·bastion 루트 3 → 10 GiB. 스냅샷 → `ModifyVolume` → `growpart`·`resize2fs`. 노드 22%, bastion 17%, DB VM(원래 10 GiB) 22%.
- **재발 방지**: `deploy/providers/zadara/host-hygiene.sh` 를 세 VM 에 적용(함정 4). 커널 헤더 제거(DKMS 없음), 커널 이미지 자동 갱신은 루트 8 GiB 이상일 때만, 옛 커널 자동 제거, 쓰지 않는 lxd 제거. 새 커널(노드 203)은 다음 재부팅 때 적용.
- **정리**: bastion SG 에서 종료한 VM(10.241.0.135)으로 가는 egress 규칙 2개 제거. 노드의 옛 이미지 정리 중 `crictl rmi --prune` 이 평소 쓰는 파드가 없는 `arg-eval-runner` 현재 이미지까지 지워 다시 넣었다(함정 5). 11/13 의 같은 명령도 당시 eval 이미지(`66033fdebe4a`)를 지웠다(오늘 배포 전 노드 이미지 목록에 없음) — 그 사이 평가를 돌렸다면 Job 이 이미지 없음으로 실패했을 것이다(실행 이력은 확인하지 않음).
- **CLI**: `arg policy calibrate` 도움말의 `(%p)` 가 Python 3.14 에서 모든 `arg` 명령의 시작을 막았다(3.12 운영 이미지는 `--help` 때만 실패). `%%p` 로 고치고 모든 하위 명령의 도움말을 렌더하는 시험을 추가했다.
- 남은 것: 외부 가용성 감시가 없어 두 번 모두 늦게 알았다.
- **추가 배포**: #222·#223·#225·#224 반영 main `3663c6c42e5b` 를 리비전 31 로 배포(로그인·`web-check` PASS, 평가 이미지 기동 확인). 옛 web 태그를 `crictl rmi` 로 지우자 같은 이미지 ID 인 현재 web 이미지까지 사라져 다시 넣고 `rollout restart` 로 확인했다(함정 5 를 `ctr images rm` 으로 정정).

## 2026-11-15 커널 재부팅 · 운영 E2E · 외부 감시

- **정정**: 위 기록의 외부 `https://<host>/readyz` 200 은 API 가 아니라 웹 SPA 의 `index.html` 이었다. Ingress 는 `/v1`·`/auth`·`/docs`·`/openapi.json` 만 API 로 보낸다. `/readyz` 는 요청마다 모델 게이트웨이를 호출하므로(`healthy()`, 3초 시간 제한) 공개하지 않는다. 외부에서 API·DB 를 확인하려면 로그인이나 API 키로 `/v1/...` 를 부른다.
- **재부팅**: 새 커널 적용. DB VM(6.8.0-149) 먼저, 그다음 K3s 노드(5.15.0-203). 노드 재부팅 중단 약 1.5분. 재부팅 전 DB 덤프를 한 번 더 받았다. 축출 때 남은 cert-manager 파드 잔해 정리.
- **운영 E2E**: `scripts/e2e.py` 를 운영 주소에 대해 33/33 통과. evaluator·viewer 는 관리자가 하루짜리 키를 발급해 쓰고 끝나자 폐기했다. 시험 프로젝트는 DB 에서 지웠다(프로젝트 FK 는 CASCADE, 감사 로그는 `SET NULL` 로 남음).
- **스냅샷**: 루트 확장 전 스냅샷 2개와 옛 K3s VM 스냅샷 2개를 지웠다. DB 데이터 볼륨 스냅샷 2개는 백업으로 둔다.
- **외부 감시**: 운영자 로컬 클러스터의 CronJob 이 5분마다 `GET /v1/projects`(프로젝트 권한이 없는 감시 전용 키, 365일) → Ingress·API·DB, `GET /`, TLS 남은 일수(14일 미만 경고)를 확인한다. 8분 넘게 실패하면 알림, 계속 실패하면 6시간마다, 복구되면 알림. 한계: 운영자 Mac 이 켜져 있을 때만 돈다. 알림 채널(메일 자격 증명)은 아직 없다.
## 2026-11-16 서비스 분석 수정 배포(리비전 38) · Zadara 시나리오 Z1~Z8

- **분석에서 찾은 것 → 이슈**: 검토 우선순위 신호 2개가 항상 False(#244), 입력 상한·교차 판정 차이가 비교 가능성에 안 잡힘(#245), 호출되지 않는 `needs_judge`(#246), 지표 문서·README 불일치(#247·#164·#179), evidence 가중치 잠정값(#248, 사람 판정 표본 필요). 버그/의도 판단은 claude-bedrock 과 논의해 정했고, PR 마다 `arg pr-check`(LLM 항목 solar-pro4) 결과를 붙였다. 머지 전 bedrock 리뷰에서 문서 사실 오류 4건(small_drop 적용 범위, 없는 API 경로, CLI 인자)을 잡아 고쳤다.
- **배포**: main `822ddf0989a0` api·web·eval, 리비전 37 → 38. 마이그레이션·차트 변경 없음. `/healthz`·`/`·인증된 `/v1/projects` 200.
- **시나리오**(실행 전 기대 결과를 이슈로 등록, bedrock 이 코드로 검토 → Zadara 클러스터 Job 실호출 4회, 24건×3회): 8개 모두 기대와 같음.
  - Z1 A/A(#254) warn(cost 미측정만), Z2 pro4→mini4(#255) **fail −13.9%p**, Z3 ci_terse(#256) 정확도 같고 토큰 −47%.
  - Z4(#257) 교차 판정 `gpt-6-luna` 는 운영 게이트웨이(Upstage)에 없어 항상 `unavailable` → 운영에서 교차 판정이 사실상 꺼져 있다(#262).
  - Z5(#258) 근거 플래그가 큐 순위를 실제로 바꿨다(`permission_denied_002` 0.31 로 4위). Z6(#259) 상한 기록.
  - Z7(#260) 예외 승인 403/422/200·감사 기록, Z8(#261) 미승인 정책 not_ready·override 409 → #195·#196 재현 완료.
- viewer 키는 하루짜리로 발급해 쓰고 폐기했다(폐기 후 401 확인). 시나리오 데이터(실행 4·비교 3·결정 4·큐 1·정책 adoption-demo)는 `real-e2e` 프로젝트에 남겼다.

## 2026-11-16 최신 main 배포 (리비전 37)

- **배포**: main `21cdc4537a11`(#242 까지) api·web·eval, helm 리비전 36 → 37. 직전 운영 이미지는 `64904c157199`(리비전 36)였다. 이 구간에 DB 마이그레이션·차트·provider values 변경은 없어 이미지 태그만 바꿨다(`helm get values` 현재 값 재사용).
- **포함된 변경**: 입력 길이 상한(#206), 판정 특수 처리(#209/#210), `unspecified_failure` 라벨(#207/#208), 프롬프트 템플릿(#240), 다크 테마(#204), 기본 교차 판정 `gpt-6-luna`(#242) 등.
- **확인**: 공개 URL `/readyz`·`/healthz`·`/` 200, api·web 파드 기동, API 로그에 오류 없음. `arg web-check`·로그인·종단 시나리오는 이번에 돌리지 않았다(키 필요).
- **전달 중 장애**: web 이미지 전송 중 bastion 연결이 한 번 끊겨 재시도했고, 세 이미지가 노드에 들어간 것을 확인한 뒤 배포했다.
- **롤백**: `helm rollback arg 36 -n arg-data`(이전 이미지는 노드에 남아 있다).

## 2026-11-13 케이스 입력(로그) 길이 상한 (#201)

- 문제: `arg/runner.py` 가 케이스의 `evidence`(로그 발췌) 전체를 상한 없이 프롬프트에 넣었다. 공개 CI 로그 150건 측정에서 한 건이 92,535 토큰이 되어 syn-pro(컨텍스트 65,536)가 HTTP 400 으로 거부했다. 다른 모델은 처리했지만 해당 호출의 비용·지연이 폭증하고, "어떤 모델에서만 실패"가 되어 비교 가능성이 깨진다.
- 변경: `ac.cap_input(text, max_chars)` 추가(기본 30,000자, 0 이면 끔). 넘으면 앞 20% + 뒤 나머지를 남기고 중간을 `…(입력 길이 상한으로 중간 생략)…` 로 생략한다(실패 원인은 보통 끝에 있다). 에이전트 호출과 판정(Evidence) 입력 **둘 다**에 같은 상한을 적용한다. `arg run --max-input-chars`(기본 30000). 호출 기록에 `input_truncated`·`input_chars`, 결과 요약에 `usage.n_input_truncated`·`input_truncated_rate`(필드가 없던 예전 원본은 0 이 아니라 null), `arg compare` 권고와 행렬 비고에 "입력의 N%가 길이 상한에 잘렸다" 표시. 스키마 갱신.
- 실제 확인(`실행확인`): 신규 시험 8개 통과(상한 이하 그대로, 상한 초과 시 길이·앞뒤 보존·원래 길이 보고, 0 이면 끔, 어댑터·스키마·비교·행렬), 전체 시험 808개 통과·148개 건너뜀(PostgreSQL 시험은 `ARG_TEST_DATABASE_URL` 이 없어 UNVERIFIED).
- 근거 수치: 수집한 공개 로그 2,999건 중 30,000자 초과는 78건(2.6%), 최대 501,118자. 중앙값은 약 2,200자라 상한이 대부분의 케이스에는 영향이 없다.
- 확인하지 못한 것: (1) 실제 모델 호출로 `arg run` 전체를 돌려 보지 않았다(시험은 호출 없이 어댑터·함수 수준). (2) 30,000자라는 기본값은 이번 로그 분포에서 정한 값이며 다른 입력(코드 diff 등)에는 맞지 않을 수 있다. (3) 케이스가 잘렸을 때 정답 근거가 생략돼 정답률이 낮아지는 정도는 측정하지 않았다. (4) 두 실행의 `max_input_chars` 가 다를 때 비교 가능성을 막는 규칙은 넣지 않았다(권고만).
## 2026-11-13 백준식 판정 보강: 정답 여러 개 허용 · 공개/비공개 분리 · 재채점 · 판정 분류 (#209)

- 문제: 공개 CI 로그 약 3,000건 측정에서 네 가지가 부족했다. (1) 정답이 둘인 케이스를 표현할 수 없어 채점 쪽에서 우회했다. (2) 프롬프트를 고친 데이터로 평가해 점수가 부풀었다(고위험 세트 +13p, 학습에 쓰지 않은 데이터 -2p). (3) 정답을 여러 번 고칠 때마다 별도 스크립트로 다시 계산했다. (4) 오답·형식 오류·출력 잘림이 모두 "틀림"으로 보였다(Haiku 응답의 약 11%가 출력 상한에서 잘렸는데 오답으로 셌다).
- 변경: **`accept`**(케이스 행의 선택 필드, 정답 허용 목록; 있는 케이스에서만 데이터셋 지문에 반영해 **기존 지문 불변**; `labels.json` 에 없는 라벨은 실행 전 거부). **`arg split`**(`sha256(seed|id)` 로 공개/비공개 결정적 분리, 케이스를 더해도 기존 배정 불변, 지문·분포 기록, 비공개에 라벨이 비면 경고). **`arg rescore`**(저장된 응답을 새 정답으로 모델 호출 없이 재채점, 새 지문과 `rescored_from` 기록, 낡은 Evidence 점수 경고). **판정 분류**(`usage.verdicts` = correct·wrong·format_error·output_truncated, 합계 = n_calls, 우선순위 출력 잘림 > 형식 오류 > 정답/오답, 예전 원본은 정답/오답만). 스키마·문서(`docs/judge-special.md`) 갱신. DeepEval 의 deprecated 필드(`additional_metadata`)는 쓰지 않고 `metadata` 를 썼다.
- 실제 확인(`실행확인`): 신규 시험 13개 통과(지문 불변/변경, 재채점·재파싱·버린 케이스·낡은 Evidence 경고, 분리의 결정성·불연속·안정성·오류·CLI, 판정 분류와 합계, 예전 원본), 전체 시험 통과(아래 참고).
- 확인하지 못한 것: (1) 실제 모델을 부르는 `arg run` 전체를 `accept` 케이스로 돌려 보지 않았다. 대신 runner 의 correctness 규칙(`ExactLabelMetric`)을 `run()` 안에서 모듈 수준 `make_exact_label_metric()` 로 꺼내 모델 호출 없이 직접 시험했고, 실행기와 `arg rescore` 가 같은 응답을 같게 채점하는지도 시험했다. (2) 공개/비공개 분리는 케이스 파일 수준이며 `arg run` 이 비공개 파일로 프롬프트를 조정하는 것을 막지는 않는다(규칙은 문서화만 했다). (3) `accept` 의 남용을 막는 장치는 없다(보고서에 비율을 적는 것을 권고). (4) 판정 분류는 호출 단위 요약이고 케이스 표에는 넣지 않았다.
## 2026-11-13 정식 라벨 `unsupported` 도입 + 합성기 v2 (#207)

- 결정(사용자): `unsupported` 를 정식 라벨로 둔다. 정의는 "그 버전·이미지·플랫폼·형식 자체를 버렸거나 deprecated, 지원 종료, 더 이상 유효로 다루지 않음". `dependency_conflict` 는 "쓰고 있는" 라이브러리·도구의 버전이 충돌하거나 요구에 안 맞는 경우. 자격 증명이 없음·틀림·만료는 `missing_secret_or_config`, 자격 증명은 인정되나 권한이 모자라면 `permission_denied`. 검사 도구의 의도적 실패·이전 단계 산출물 없음은 `other`(**작성자의 가정, 팀 확정 필요**).
- 근거: 공개 CI 실패 로그 약 3,000건 측정에서 약 0.7%가 이 유형이었고, 라벨이 없어 모델 다수가 `denied` 키워드 때문에 `permission_denied` 로 분류했다(예: `denied: unknown manifest class`, `version '3.8' ... not found for Ubuntu 26.04`).
- 변경: `arg gen synth --synth-version 2`(라벨 10종: v1 8종 + `unsupported` + `other`, 경계 쌍 시그니처, 독립 판독기 확장). **v1(기본)은 바꾸지 않았다**: 같은 시드면 이전과 바이트 단위로 같은 케이스이며 고정 지문 시험(시드 3·11·4)이 보장한다. 이유: 승인된 데이터셋의 지문을 보존해야 하고 `arg gen` 의 약속이 "같은 시드면 항상 같은 케이스"이기 때문이다. v2 의 추가 난수는 `_fills_v2` 로 분리해 v1 난수 수열을 건드리지 않는다. `build_real.py`·`label_report.py` 라벨 목록과 `logchunks.py` 후보 규칙에 `unsupported` 추가.
- 실제 확인(`실행확인`): 신규 시험 통과(v1 지문 불변, v2 결정성·10 라벨 균형·모든 난이도에서 판독기 100% 일치, 401/403·`denied` 함정·산출물 없음 등 겉모습이 비슷한 줄을 판독기가 구분), `tests/gen` 와 인접 시험 173개 통과. CLI 로 v2 20건·1,000건 생성해 검증 통과 확인.
- 확인하지 못한 것: (1) **기본값은 v1 로 두었다** — v2 를 기본으로 바꾸는 시점은 팀 결정이 필요하다. (2) 합성 시그니처는 실제 로그 분포를 대표하지 않는다(실제 로그로 만든 `unsupported` 사례는 공개 로그에서 약 0.7%로 드물다). (3) `data/ci/` 의 기존 데모 케이스·프롬프트·`labels.json`·프런트 데모 데이터는 8종 그대로 두었다(8종 평가의 지문·시험이 달라지지 않게). 새 라벨을 쓰는 프롬프트와 JSON 출력 파서는 별도 작업이다. (4) 라벨러가 실제 로그에 `unsupported` 를 붙이는 사람 검토는 아직 하지 않았다.

## 2026-11-13 웹 콘솔 다크 테마 — 발표 덱 팔레트 (#203)

- 기본 화면을 다크로 전환(OS 설정과 무관). 팔레트는 팀 최종 발표 자료(.pptx)에서 추출: 네이비 `#16233B`, 골드 `#E8A200`, 슬레이트 `#46566F`, 블루그레이 `#93A6C2`, 짙은 배경 `#151F33`, 청록 `#4BACC6`, 초록 `#2E9E6B`, 빨강 `#C0504D`. 글자용 초록·빨강은 어두운 바탕에서 대비가 모자라 밝게 조정(`#5CC795`, `#F08A86`).
- 변경: `frontend/src/index.css` 토큰 교체(`--surface-2`, `--border-strong`, `--on-accent`, `--on-danger`, `--warn`, `--thead-text`, `--font-sans` 추가), 기본 버튼·활성 탭은 골드 바탕+어두운 글자, 표 머리글·활성 메뉴·로고 마크·흐름도 테두리 조정, 상태 경고색은 토큰 사용. 하드코딩 색 4곳 정리: 차트 계열색(`ApiApp.tsx`), API 키 발급 안내 박스(`ApiKeysScreen.tsx`), PWA `theme_color`/`background_color`(`vite.config.ts`), `index.html` theme-color. 밝은 테마는 `<html data-theme="light">` 로만 켠다(기본 아님). 글꼴은 `Freesentation` 우선 지정(파일은 저장소에 없음).
- 설계 결정: 조작 요소(입력·버튼) 경계는 `#6B7E9B`(면 대비 3.52:1, 비텍스트 대비 3:1 기준)로 두고, 카드·표의 장식 경계는 `#2A3A58`(1.45:1)로 둬 구분했다. 장식 경계는 내용 이해에 쓰이지 않는다는 판단이다.
- 실제 확인(`실행확인`): `npm test` 49개 통과, `npm run build` 성공(PWA precache 16개). 내장 브라우저로 로컬 API 모드(SQLite + 데모 시드)에서 로그인·대시보드·비교·결정·승인·관측·모바일 폭(375px) 화면 확인. 렌더링된 글자 107곳의 대비를 화면에서 측정: 미달 0건, 최저 5.51:1(상태 뱃지). 계산상 본문 15.2:1, 보조 글자 5.9~6.6:1.
- 확인하지 못한 것: (1) 실제 Freesentation 글꼴이 설치된 환경의 모양(이 PC에서는 대체 글꼴로 보였을 수 있음), (2) 차트(관측 탭)는 Prometheus 미설정이라 계열색을 화면에서 못 봄(색은 면 대비 5:1 이상으로 계산만), (3) API 키 발급 안내 박스는 키를 발급하지 않아 화면 미확인, (4) 모바일은 에뮬레이션만(실기기 아님), (5) 색 구별이 어려운 사용자를 위한 별도 점검 없음(상태는 색과 글자를 함께 표시하는 기존 구조에 의존).
- 이전부터 있던 문제(이번에 고치지 않음): 375px 폭에서 `table.metrics` 가 폭 421px 로 페이지 가로 스크롤을 만든다. 색 변경과 무관하다.

## 2026-11-14 웹 콘솔 구성 교체(화면 틀 아님, 안쪽 레이아웃) — 발표 덱 구성 (#203 계속)

- 사용자 지적(11/13 밤): "사이트의 틀 자체는 정말 좋았지만 나머지 구성은 완전히 꽝이야." 11/13 PR의 다크 테마는 **색만** 덱에서 가져왔고, 카드·흐름도·배지 같은 **구성**은 그대로였다. 이번에는 색은 그대로 두고(다크 유지, 사용자 지시) 구성만 덱(`Argus_2차자료_이은총.pptx` 8장, `T1-ARG-발표_v5.pptx` 13장)에서 가져왔다.
- 가져온 패턴과 적용한 곳:
  - **섹션 제목**: 작은 금색 라벨 + 굵은 큰 제목 + 금색 밑줄(덱의 모든 본문 슬라이드 머리). `index.css` 의 `h2`를 전역으로 바꿈(1.4rem·800·3px 금색 밑줄). 카테고리 라벨(`.eyebrow`)은 CSS 만 준비, 아직 쓰는 곳 없음(후속).
  - **결정 칩 + 설명 카드**(덱 "DECISION" 슬라이드: pass/warn/fail/not_ready 색칩+한줄설명): 새 `DecisionLegend` 컴포넌트, `Dashboard` 맨 위에 추가. 기존 `pill` 은 테두리만 있는 outline 배지였는데 덱처럼 **채운 색**으로 바꿈(`tone-good/bad/warn`).
  - **쉐브론 화살표 흐름도**(덱 "삽입 위치와 구성"/"대시보드가 아니라 릴리스 게이트" 슬라이드): 온보딩의 `FlowDiagram` 을 SVG 사각형+화살표에서 **CSS clip-path 쉐브론**(색이 채워진 화살표 블록이 겹쳐 이어짐)으로 바꿨다. `role="img"` 와 접근 가능한 이름(`데이터 흐름: ...`)은 그대로 유지해 기존 테스트(`ApiApp.test.tsx` 의 `/데이터 흐름/`)를 깨지 않았다.
  - **통계 카드 숫자 강조**: `.run`(대시보드의 release 통과율·예외 승인 카드)에 금색 상단 띠를 추가하고 `.big` 숫자를 2.2rem·800·금색으로 키움(덱의 큰 숫자 카드 느낌).
- **바꾸지 않은 것(사용자 지시 "다크 모드 형태는 유지해")**: 색 토큰(`--bg`, `--accent` 등)은 11/13 PR 그대로. 라이트 테마(`data-theme='light'`) 오버라이드도 그대로 둠.
- **확인한 것(`실행확인`)**: `npx vitest run` 49개 전부 통과(결정 배지·흐름도 접근성 테스트 포함). `npm run build` 성공(PWA precache 16개, 번들 크기 변화 미미).
- **확인하지 못한 것**: 실제 브라우저 화면(사용자가 직접 보기로 함, "시각적 확인도 그때 내가 알아서 할게"). 카드 그리드(덱의 IMPLEMENTED/KNOWN ISSUES 3열)와 아키텍처 표(덱 slide 7) 패턴은 이번에 적용할 화면을 찾지 못해 보류했다 — 관측 탭이나 비교 상세 화면에 쓸 후보로 남겨 둔다. `.eyebrow` 라벨도 실제로 쓰는 곳이 아직 없다.
- 커밋은 `feat/203-dark-theme-deck-palette`(PR #204, 병합 대기)에 이어서 쌓음. 병합은 하지 않았다.

### 리틱체(REATIC) 글꼴 적용 (2026-11-14, #203 계속)
- 사용자가 직접 화면을 보고 지시: 헤더·로그인 구성이 안 보여 다시 확인했더니 미리보기 서버가 구성 교체 커밋보다 13시간 전 빌드를 그대로 서빙하고 있었다(새로 빌드해 교체, 코드 문제 아님). 이어서 "리틱체"(리틱인더스트리 제작, https://www.reaticindustry.com/reaticfont) 적용을 요청받음 — 상업·비상업 모두 자유 이용 라이선스(사용자 확인, `LICENSE.txt` 동봉)이나 파일 재배포·수정은 금지.
- 받은 TTF(9종: Light/Regular/Bold × Narrow/Regular/Wide) 중 **Regular·Bold 두 벌만** `fontTools`로 woff2 변환해 번들에 넣음(원본 TTF 약 2.8~3.0MB/벌 → woff2 변환 후 174~178KB/벌, 9종 전부 넣으면 약 25MB라 과도함). `frontend/src/assets/fonts/REATIC-{Regular,Bold}.woff2` + 라이선스 사본.
- `index.css`에 `@font-face` 2개(weight 400/700) 추가, 기존 `--font-sans` 변수 맨 앞에 `'REATIC'`을 넣어 **화면 전체(본문 포함)**에 적용(사용자 지시: "다른 곳에서도 보여야 되니, 폰트가 당연히 들어가 있어야 해" — 제목에만 적용했던 1차 시도를 본문까지 확대).
- **겪은 문제**: 처음에 `body` 규칙에 `font-family: 'REATIC', ...`를 따로 추가했는데, 바로 아래 기존 `font: 15px/1.55 var(--font-sans)` 축약 속성이 같은 규칙 안에서 더 뒤에 있어 `font-family`를 포함한 모든 하위 속성을 덮어써 버려 적용이 안 됐다(computed style이 여전히 `Freesentation, Pretendard...`). `--font-sans` 변수 자체를 고치는 방식으로 수정해 해결.
- **확인한 것(`실행확인`)**: `document.fonts`로 Regular·Bold 둘 다 `status: loaded` 확인, `getComputedStyle(h1).fontFamily`가 `REATIC, Freesentation, ...`로 나옴, 내장 브라우저 스크린샷으로 로그인 화면·온보딩 카드·버튼까지 전부 리틱체로 바뀐 것을 눈으로 확인. `npx vitest run` 49개 전부 통과, `npm run build` 성공.
- **확인하지 못한 것**: 본문(단락) 분량이 많은 화면에서 가독성(이 글꼴은 "모션그래픽 특화" 디스플레이 서체라 긴 본문에는 원래 용도가 아님) — 사용자가 직접 보고 판단하기로 함. 모바일 폭에서의 줄바꿈도 이번에 다시 보지 않았다.

### 리틱체 → Freesentation 교체, 로그인 버그 발견·수정, 설명 카드 압축 (2026-11-14, #203 계속)
- **사용자 피드백**: 리틱체는 어울리지 않음(글자 간격 문제만이 아니라 "촌스러움") → OFL 무료 폰트 **Freesentation**(프리젠테이션, 본고딕+Roboto 기반, https://github.com/Freesentation/freesentation)으로 교체. REATIC 파일 전부 삭제, Regular·Bold 두 벌만 woff2 변환해 교체(라이선스 사본도 교체). h2·`.big`의 음수 `letter-spacing: -0.01em` 두 곳도 제거(한글에 음수 자간은 권장 안 됨).
- **로그인 버그 발견·수정**: 사용자가 "대시보드 안쪽이 전혀 안 바뀌었다"고 지적 — 확인해 보니 로그인(`POST /auth/login`)은 200이지만 그 뒤 `GET /auth/me`가 계속 401이라 실제로 로그인된 화면을 아무도(사용자도 저도) 보지 못하고 있었다. 원인: 로컬 API가 운영용 `__Host-` 접두사 Secure 쿠키를 쓰고 있어서, 암호화 안 된 로컬 미리보기(http://127.0.0.1:18080)에서는 브라우저가 그 쿠키 저장을 거부함. `ARG_INSECURE_COOKIES=1`로 API 프로세스를 재시작해 해결(DB 경로도 git-bash 스타일 `/c/...`를 쓰면 sqlite가 못 여는 것을 발견해 Windows 스타일 `C:/...`로 수정).
- **로그인 후 실제로 확인한 것**: 대시보드에 로그인 전 화면(쉐브론 흐름도·결정 범례)만 새 구성이 적용돼 있고, 로그인 후 본문(결정 분포·최근 결정 추이·실행 상태)은 그대로 막대·목록이라는 사용자 지적이 맞았음을 눈으로 확인. PPT 2개(Argus 8장·T1-ARG-발표_v5 13장) 재검토해 6개 패턴을 대시보드/비교 화면에 매칭하는 제안표를 사용자에게 제시, 진행 순서 확인받음(제안 먼저 → 승인 후 구현, 아직 구현 전).
- **설명 카드 압축**(사용자 지시: 각 섹션 최대 3줄, 로그인 화면도 줄글 대신 컴팩트하게): `TokenHelp`·`DataIntakeHelp`·`NoProjectsHelp`의 긴 `<ul><li>` 문장형 설명을 새 CSS 클래스 `.info-cards`/`.info-card`(금색 밑줄 제목 + 금색 사각 불릿, Argus 슬라이드4 패턴)로 교체, 문장을 짧은 구로 줄임. `OnboardingGuide`의 4문장 단락도 2줄로 축약.
- **겪은 문제**: 텍스트를 줄이면서 `ApiApp.test.tsx`의 `POST /v1/projects/{slug}/runs` 정확한 문자열 검사가 깨짐(너무 줄여서 `/runs`만 남김) → 실제 API 경로는 그대로 두고 설명 문장만 줄이는 쪽으로 다시 고쳐 통과.
- **확인한 것(`실행확인`)**: `npx vitest run` 49개 전부 통과, `npm run build` 성공. 내장 브라우저로 로그인 → 대시보드 → API 키 화면까지 실제로 들어가 로그인 화면 압축·API 키 화면의 카드 그리드를 스크린샷으로 확인.
- **다음 할 일(승인 대기)**: 대시보드 본문(결정 분포·추이·실행 상태)과 비교·결정 화면의 지표 표를 PPT 패턴(숫자 카드·판정 카드·타임라인·bar chart)으로 바꾸는 구현.

### 화면 구성 재설계 — 세로 나열 → KPI·패널·2단 (2026-11-14, #203 계속)
- **지적**: 대시보드 하단·승인·사람 검토·사용량·API 키가 `h3 + ul.plain` 세로 나열, `새로고침`이 표 아래, 제목이 상단 h1과 본문 h2로 중복. 계획서: `cloud_bro_4/plan/2026-11-14_웹콘솔-화면구성-재설계-계획.md`(사용자 결정: 표는 카드 안에 넣기, 대시보드 KPI는 통과율·예외 승인·최근 실행·차단된 결정, 마지막에 한 번만 보고).
- **공통 부품**(`frontend/src/layout.tsx` + `index.css` 끝): `PageHeader`(제목+설명+오른쪽 동작 버튼), `Panel`(머리줄+본문), `Split`(2단, 900px 이하 1단), `KpiGrid/KpiCard`, `StatusTiles`, `RankBars`, `Steps`, `Callout`, `EmptyLine`.
- **화면별**: 대시보드(KPI 4칸 + 결정 분포 누적막대 | 추이 타임라인 + 위반 규칙 막대 | 실행 상태 타일), 비교·결정(결정 패널+base→head 패널, 지표 표·케이스 표를 패널 안에), 실행(KPI + 표 패널, 새로고침은 머리줄), 승인(진행 Callout + 데이터셋|정책 카드), 사람 검토(Steps + 큐 목록|아이템 카드), 사용량(합계 KPI + 표 패널), API 키(상태 KPI + 새 키|발급된 키 2단), 관측(머리줄 기간 select). `DecisionLegend`와 안 쓰는 CSS(`.big/.bar*/.trend/.dot*/.decision-legend*`) 삭제.
- **테스트**: 기존 49개 + 새 5개(새로고침이 머리줄에 있음, h1 하나, 대시보드 KPI 4칸·`ul.plain` 없음, 승인 카드, 사용량 합계) = 54개 통과. `tsc -b`·`npm run build` 성공. 한 번 `shows not_ready…` 테스트가 부하 때문에 시간 초과로 실패했다가 재실행에서 통과(타이밍 민감, 코드 문제 아님).
- **겪은 문제**: ① 실행 표(`.cases`의 `min-width: 860px`)가 패널 안에서 잘려 4번째 열이 안 보임 → `.panel .cases { min-width: 0 }`. ② 토큰 합계 `46,678 tok`이 줄바꿈 → KPI 값 `nowrap` + `clamp` 글자 크기. ③ 가격이 전부 미등록인데 `≥ $0.00`으로 보여 오해 소지 → `가격 미등록`으로 표시(기존 테스트의 `모름` 단독 텍스트와 겹치지 않게 다른 문구).
- **확인한 것(`실행확인`)**: 사용자 Chrome(Claude in Chrome 새 탭)에서 서비스 워커·캐시 삭제 후 새로고침, 로드된 번들 해시가 새 빌드와 같음을 확인한 뒤 로그인 상태로 8개 탭을 1440×900으로 캡처. 375px 폭(내장 브라우저)에서 대시보드·비교·사람 검토가 1단으로 쌓이고 가로 스크롤 없음(`scrollWidth 375/375`).
- **확인하지 못한 것**: Chrome 창은 최소 폭 때문에 375px로 줄지 않아 모바일은 내장 브라우저로만 확인. 모바일에서 비교·결정 화면은 데이터 로딩 직후 화면만 봤고 지표 표 가로 스크롤은 직접 보지 못함. 데모 데이터가 적어(실행 2건·결정 1건) 추이·위반 규칙 막대가 빈약하게 보임.

### 후속: 결정 추이 호버·로그인 소개 재설계·리틱체 재시도 결과 (2026-11-14, #203 계속)
- **결정 추이 호버 상세**: 대시보드 `최근 결정 추이` 칸에 마우스(또는 Tab 포커스)를 올리면 몇 번째·판정·시각·예외 승인 사유·위반 사유(최대 3개)가 말풍선으로 뜬다. 패널의 `overflow: hidden`에 잘리지 않게 이 패널만 `tip-host`로 visible. 말풍선은 `role="tooltip"`이지만 칸이 `role="img"` 안에 있어 스크린리더에는 요약(`aria-label`)만 읽힌다(한계).
- **로그인 소개**: 쉐브론(두 줄로 꺾임) → 번호 원 카드 4개 한 줄 + 화살표 + 강조 박스. 안내 카드(`.help`)는 폭 제한 해제.
- **간격 보정**: `h2 + * { margin-top }`이 패널 머리의 오른쪽 컨트롤을 밀어 내려 제목과 어긋났고(`.panel-head > .panel-aside`로 해결), 패널 안 요소 간격 14px, 필터·페이지 이동·라벨+입력 간격 확대.
- **테스트 안정화**: `shows not_ready…`가 부하 때 1초 대기를 넘겨 간헐 실패 → 해당 `waitFor`를 5초로.
- **리틱체 재시도 결과: 채택하지 않음.** Regular/Bold 폭으로 적용해 보니 글자 폭이 넓어 줄바꿈이 크게 늘고, 크기를 줄이면 "자음·모음·받침 분리형" 획이 작은 글씨에서 뭉개졌다. Narrow 폭은 시험하지 않았다(큰 제목 한정 사용은 보류). 사용자 판단으로 Freesentation 유지, 크기·자간 원복(13px/87.5%/0.02em 규칙 삭제). REATIC 파일·`@font-face`는 저장소에 남겨 두었다(스택에서 빠져 있어 로드되지 않음).

### 모델·프롬프트 버전 기록 (2026-11-16, 브랜치 feat/record-versions)
- **지시**: "모델 버전 기록을 구현하는 것이 핵심이고 앱에도 구현", "프롬프트 올리는 것마다 버전이 붙어야 하는 건 기본".
- **확인한 현재 상태(구현 전)**: 프롬프트 저장소(`POST /prompts`)는 올릴 때마다 버전이 붙지만 평가 실행이 그 버전을 가리키지 않았다(`Run.prompt_version_id` 는 비어 있는 채 어디에서도 채우지 않음, `arg run` 은 `data/prompts/<name>.txt` 만 읽음). 모델은 응답 `model` 필드의 **목록**(`response_models`, #191)만 있고 값별 호출 수·게이트웨이 정보·교차 판정 기록이 없었다.
- **실제 응답 확인**(LiteLLM 1.104.0 → Upstage solar-mini4, 호출 3회, 추정 비용 약 $0.00005): 응답 `model` 은 별칭 `solar-mini4` 그대로, `system_fingerprint` 는 null, 헤더 `x-litellm-model-name`=`openai/solar-mini4`, `x-litellm-model-id`=64자 해시, `x-litellm-version`=`1.104.0`. 즉 이 제공사는 별칭 뒤 스냅샷을 알려 주지 않는다 → 기존 `response_models` 만으로는 별칭 뒤 모델 변경을 감지할 수 없다. 게이트웨이 상위 모델 이름·배포 식별자·버전을 추가로 기록한다(`api_base` 는 내부 주소일 수 있어 기록하지 않음).
- **구현**: `arg/versions.py`(기록·요약·`prompt_digest` 단일 출처), `common.call_llm`(헤더 3개), `runner`(판정·교차 판정 사용량에 값별 호출 수, 한 실행 안에서 식별자 둘 이상이면 경고), `adapter`(에이전트·판정·교차 판정 필드, `prompt_name/version/source`), 스키마, `compare`(판정 모델의 게이트웨이 상위 모델 이름이 겹치지 않으면 비교 불가, 에이전트·교차 판정 식별자 차이·한쪽 기록 없음·혼재·게이트웨이 버전 차이는 권고, 리포트 버전 표, `comparison.versions`), API(`prompt_id` 를 `name@vN`/`name:라벨`/이름으로 받아 저장소 버전으로 해석해 `prompt_version_id` 를 채움, `GET /prompts/{name}/versions/{N}`, 실행 조회의 `prompt`·`versions`), Job(`ARG_PROMPT_SOURCE=registry` 이면 본문을 API 에서 받아 지문 확인 후 실행), CLI(`--prompt NAME@vN`, `--prompt-ref`, `--prompt-source`, 버전 없을 때 안내), 웹 콘솔(비교 상세·정적 화면의 프롬프트·모델 버전, 실행 목록).
- **겪은 문제**: ① API 계층이 `arg.runner` 를 import 하면 `test_import_boundary` 가 실패 → `prompt_digest` 를 `arg/versions.py` 로 옮기고 `runner.prompt_digest` 는 같은 함수의 별칭으로 둠. ② 로컬 Windows 에서 `RunForms.test.tsx` 의 `cmpLabel` 1개가 `virtual:pwa-register/react` 해석 오류로 실패 — 변경 전 main 에서도 같은 실패라 이 변경과 무관(CI 는 리눅스).
- **확인하지 못한 것**: PostgreSQL 변형 시험(이 PC 에 DB 없음), 쿠버네티스 Job 의 실제 실행, 다른 제공사의 응답 필드, 실제 브라우저에서의 눈 확인. 자세한 한계는 `docs/versions.md` 3절.

## 남은 이슈 처리와 Zadara 리비전 40·41 (2026-11-16 오후)

| 이슈·PR | 한 일 | 확인한 것 | 확인하지 못한 것 |
|---|---|---|---|
| #28 (#291), #284~#286 (#292), #175 문서 (#287) | 멀티테넌시 overlay, 파일럿 오탐 수정, 파일럿 문서 머지 | CI·bedrock 리뷰 | 외부 팀 섭외(#175, 사람 몫) |
| #187 (#293) | 저장된 출력을 다른 판정 모델로 재채점(`arg rejudge`), 일치도(`arg judge-agreement`). 다른 입력·다른 판정 프롬프트면 거부, 판정 전부 실패면 오류 | PR #277 raw 72쌍: pro4 자기 재채점 κ 0.69/0.90, mini4 0.30/0.72, syn-pro 0.58/1.00 | 표본 24케이스 |
| #167 (#294, #297) | Job 의 API 연결 거부를 연결 단계에서만 재시도, 모델별 출력 상한 `evalJob.maxTokens`(syn-pro 1024). 3모델 × 5회 분산 실측 | Zadara 실호출: 정답률 pro4 95.8±0.0, mini4 86.7±4.1, syn-pro 99.2±1.7 | 연결 거부의 원인이 네트워크 정책 적용 지연이라는 것은 추정 |
| #194 (#295) | PR 1회 평가 p50/p90 실측과 시간 추정식 | `arg run` 25회 p50 113초, PR 1회 p50 226초, 약 $0.045 | 429 재시도 횟수(기록 안 함) |
| #45 후속 (#296) | 단가표에 있는 모델에 '비용 미측정' 경고가 잘못 나오던 것 수정 | 리비전 41 에서 경고 사라짐 | — |
| #168 (#298) | 공격 지표 변별력 시험(가짜 취약 모델), 공개 레드팀 대비 빠진 유형 표 | 시험이 카탈로그 13항목 모두 사용 | 실제 모델 대조는 요인이 섞여 결론 못 냄 |
| #202 (#299) | 검사 도구의 의도적 실패는 `other`(새 라벨 없음), 전후 실측 | 규약 넣기 전→후 `other` 정답: pro4 3/30→27/30, mini4 0/30→26/30 | 세트가 합성 16건 |
| #189 (#300) | 케이스 단위 짝지은 부트스트랩 비열등성 판정(정책 선택, 기본은 기존 `within_noise`) | A/A·회귀 비교표(실행 18개). 개선 방향 단조성 시험 | 24케이스로는 새 방식 오경보가 높아 기본 전환 안 함 |
| #174 (#301) | LogSage 94건 원인 라벨(모델 라벨러 2개, κ 0.81, 조정 13건), solar-pro4 실호출 | 정답률 83.0%, 인용이 사람 표시 구간 안 79/91 | 라벨러가 사람이 아님(provisional) |
| #176 (#302) | pr-check LLM 항목 라벨 코퍼스 36건과 정밀도·재현율 | pro4 1회 호출: 보안 P 0.58 R 0.83, 코드 P 0.82 R 1.00, 계약 P 0.75 R 1.00. mini4 는 계약 항목 재현율 0 | 코퍼스가 합성·작성자 라벨 |
| #248 (#303) | classify-p1 JSON 답에서 근거 규칙 점수가 늘 '미측정'이던 결함 수정. 가중치 재보정 시도 | LogSage 91건에서 가중치 0~1 모두 AUC 0.59~0.60 → 0.7/0.3 유지 | 사람이 판정한 근거 품질 표본 |

배포
- 리비전 40(`3b39cc0`): DB 백업 뒤 마이그레이션 0012·0013 적용, `ARG_EVAL_MAX_TOKENS` 반영.
- 리비전 41(`70fb4ca`): DB 백업(`~/.arg/zadara/backup-20261116-151055`) 뒤 배포, 실행 1건(`60d8d148`) 성공 확인.

관찰
- 에이전트 동작을 바꾸지 않은 PR(#300)의 PR 평가가 두 번 fail(−8.3%p, −6.9%p)했다. 같은 base 커밋도 실행마다 86.1%와 90.3%로 달랐다. 케이스 24건 · 반복 3회의 게이트는 이 정도 흔들림을 회귀로 볼 수 있다(`docs/paired-bootstrap.md`).
- GitHub Actions 는 비공개 저장소라 분 단위 과금 대상이다. 2026-11-16 하루 약 280분(tests 184, pr-eval 87, pr-check 11).

## PR 게이트 48건, 권한 합성, CI self-hosted (2026-11-16 밤 ~ 11-17)

| 항목 | 한 일 | 확인한 것 | 남은 것 |
|---|---|---|---|
| CI (#305, #307) | GitHub 호스티드 러너 중단. 모든 워크플로를 Zadara k3s 의 러너 파드(`arg-ci`)로 옮김 | 시험·PR 점검·PR 평가가 `zadara-arg-ci-1` 에서 통과. 러너에서 클러스터 내부·DB VM·k8s API 차단 확인 | 러너 1개라 작업이 차례로 돈다. `publish-images` 는 Docker 가 없어 꺼 둠 |
| PR 게이트 데이터셋 (#308) | 24건 → 48건(새 24건은 Kiro 작성, provisional). 서버 `pr_gate_cases` v1(지문 `db6d919f01d5c16e`) 승인 | 48건 실호출 A/A −2.08%p(흔들림 안). 이후 PR 3건 모두 PASS | 새 24건 사람 확인 |
| #288 (#309) | 조직 멤버십, 팀·조직 역할 합성(파생 역할 상한 evaluator, API 키 제외, `ARG_ROLE_COMPOSITION`) | bedrock 설계·보안 리뷰 2회. 지적(잠든 팀 행, 동시 강등, 이름 탐색) 수정. SQLite 1454·PG 1691 통과 | 멱등키·`Member.user_id` 는 범위 밖(필요 시 별도) |
| #290 (#310) | API 키 소유자(user/team, org), `create-admin` 감사 기록, `--only-if-no-admin` | 마이그레이션 0015, 배포 시 부트스트랩 Job 통과 | 게이트웨이 가상 키는 Upstage 에 없어 해당 없음 |
| #289 (#311) | 팀·조직 단위 사용량 집계(`projects.team_id` 기준) | 운영: 조직 사용량 81회·프로젝트 3개 | — |

배포: DB 백업(`~/.arg/zadara/backup-20261117-102946`) → 리비전 42(합성 off, 마이그레이션 0014·0015) → 운영 DB 에서 합성 diff 0건 확인 → 리비전 43(합성 on). 실행 `db3dd08e` 성공.

## 2026-11-18 하락·상한 규칙을 승인 여부와 관계없이 적용 (방안 A)

| 단계 | 한 일 | 이유 | 확인한 것 | 확인하지 못한 것 |
|---|---|---|---|---|
| `arg/policy.py` | 지표 위반·미측정·예산 상한 사유를 항상 `enforced: true` 로 만든다. 승인은 `pass` 에만 필요하다(위반 없음 + 승인 없음 = `not_ready`, 위반 + 승인 없음 = `fail`) | 새 데이터셋으로 돌린 비교가 정확도 하락에도 `fail` 이 안 되던 문제(사용자 11/16 지적, 익명 서면 피드백 E, 동석님 검토). 결정 기록 `docs/decisions/2026-11-18-enforce-drops-before-approval.md` | 기존 시험 5개가 옛 동작(참고용)을 고정하고 있어 새 규칙에 맞게 고치고 신규 3개 추가. 정책·미터링·CI 게이트·통계·작은 하락 시험 126개 통과 | 전체 시험·CI 결과(PR 에서 확인). 운영 서버에 배포하지 않았다. 승인 전 임계값이 임의 시작값이라 승인 전 `fail` 이 과할 수 있음 |
## 2026-11-18 참고용 요약 점수 (현장 피드백 '100 → 80')

| 단계 | 한 일 | 이유 | 확인한 것 | 확인하지 못한 것 |
|---|---|---|---|---|
| `arg/summary_score.py`, `arg/ci_gate.py` | PR 코멘트 맨 위에 품질 지표 균등 평균 요약 점수(base → head)를 한 줄로 보여 준다. 판정에는 쓰지 않는다 | 10/31 현장 피드백 요점 3(종합 점수) | 시험 7개(균등 평균, 품질 지표만, 한쪽 값 없으면 제외, 범위 밖 값 무시, correctness 필수, 코멘트 위치, 정책이 이 모듈을 읽지 않음) | 가중치 근거가 없다(균등). 케이스별 입력/과거/현재 화면은 만들지 않았다. 웹 콘솔·`arg report` 에는 아직 표시하지 않음 |

## 2026-11-18 첫 로그인 비밀번호 변경 강제 (#313)

| 단계 | 한 일 | 이유 | 확인한 것 | 확인하지 못한 것 |
|---|---|---|---|---|
| 비밀번호 변경 강제 | `users.must_change_password`(마이그레이션 0016), `PATCH /auth/password`, 쿠키 세션 가드(변경 전 403), `create-admin --require-password-change`(`--random` 이면 자동, Helm 부트스트랩 Job 이 붙임), 웹 콘솔 변경 화면 | 오픈소스 공개 전 필수: 임시 무작위 비밀번호를 그대로 쓰는 것을 막는다(동석님 검토 `공개-전-필요사항-검토.md`) | PW-0 로 코드에 변경 기능이 없음을 먼저 확인. API 시험 12개(SQLite), CLI·마이그레이션 시험, 프론트 시험 8개, 타입 검사 통과. 변경 필수 세션이 `/v1/*` 에서 403, 변경 뒤 세션 교체, 감사 기록에 비밀번호 값 없음, CSRF·Bearer 거부, 실패 시도 카운터 | PostgreSQL 변형 시험은 이 PC 에 DB 가 없어 건너뜀(CI 에서 확인 필요). 운영 클러스터 배포와 마이그레이션 적용은 하지 않음. 기존 설치 계정에 강제하는 CLI 는 없음. API 키는 강제 대상이 아님 |

## 2026-11-18 제품 핵심 구현 (브랜치 `feat/product-core`, PR 하나)

사용자 지시: 단계별 PR 대신 한 PR 로, 계획서(`plan/arg-agenda-1to5-plan-1116.md`)의 미구현 항목을 구현한다. 모델 호출이 드는 측정과 배포는 하지 않았다(승인 대상).

| 영역 | 구현 | 시험 |
|---|---|---|
| 모델 사전 검증(P0-1) | `arg/preflight.py`: 키 -> 모델 목록 -> 시험 호출 1회, match/alias_only/mismatch/unavailable, 재사용 시간 제한, `arg run` 연결, 결과 옆 파일 `<out>.preflight.json`(결과 JSON 에 넣으면 배포 전 서버가 422 로 거부해 뺐다) | `tests/test_preflight.py` |
| 결정 트리(P1) | `arg/tree/`(형식·check·walk·draft·extract·report·approve), `arg tree`, `trees/example-ci-failure.yaml` | `tests/test_tree.py` |
| 단계 판정·기준 답·사람 질문(P2·P3) | `arg/tiers.py`, `arg/refanswer.py`, `arg/human_queue.py`, `arg/answer_type.py`, `arg/judges_jev.py`(공급자 미연결), `arg refs` | `tests/test_tiers_refanswer.py`, `tests/test_refs_jev.py` |
| GitHub App(P5) | `arg/github_app/`, `POST /github/webhook`, 마이그레이션 0017(테이블 3개, id 는 BigInteger) | `tests/test_github_app.py`, `tests/api/test_github_webhook.py` |
| SDK·`--entry`·`arg server`(P9·P11) | `arg/sdk/`, `arg run --entry`, `arg calls`, `arg server`(SQLite 기본) | `tests/test_sdk.py` |
| 트리 변경 PR(D-29) | 체크리스트 `ai_tree_changed`, 트리 한 개로 base·head 비교 | `tests/test_checklist*.py` |

시험이 잡은 결함: (1) GitHub App 로그 마스킹에서 기존 마스커가 PEM 헤더를 먼저 바꿔 비공개 키 본문이 남음 -> 마스킹 순서 고정. (2) `parse_label_ex` 가 읽지 못한 첫 줄을 라벨처럼 돌려줌 -> 후보 이름이 아니면 라벨 없음. (3) YAML 1.1 이 `yes`/`no` 키를 불리언으로 읽음 -> 문자열로 되돌림. (4) GitHub run·job id 가 21억을 넘어 Integer 로는 모자람 -> BigInteger.

임시 기본값(테스트 때 사용자와 확정, 결정 대기): D-1 fork PR 코멘트 끔, D-2 질문 상한 20, D-7 표본 5, D-13a 사전 검증 재사용 3600초, D-23 SDK 사전 검증 `warn`.

**하지 않은 것:** 대시보드 트리 보기·검토 화면(설계안 확인 필요), 결과 JSON 스키마 변경(기준 답·경로·사전 검증 필드: 서버를 먼저 배포한 뒤에야 가능), 사람 답의 DB 저장, 기록의 서버 업로드, jev 공급자 연결, P1-0·P7 측정(모델 호출 승인 필요), 실제 GitHub 설치·배포·M4 재실행(승인 필요), PyPI(라이선스 #6).

## 2026-11-18 남은 작업 (브랜치 `feat/real-gate-dataset`)

- **실데이터 게이트 데이터셋 후보:** `data/ci/real/`(LogChunks CC BY 4.0 실제 로그 83건, 신뢰도 high 만, **잠정 라벨**, 라벨 5종, `SOURCES.md` 에 출처 표기), 재현 `scripts/build_pr_gate_real_cases.py`, 시험 `tests/test_pr_gate_real_cases.py`, 전환 절차 `docs/operations.md`. 워크플로·서버에는 연결하지 않았다(라벨 사람 확정과 서버 승인이 먼저).
- **차단 -> 수정 -> 재평가:** `tests/test_block_fix_reeval.py`, `docs/demo-regression-prs.md`.
- **프레임워크 연결:** `arg/sdk/integrations.py`(`record_call`, LiteLLM 성공 콜백). LiteLLM 공식 문서로 시그니처·등록 방식·`kwargs` 키를 확인했고, 응답 본문·토큰 읽기와 `start_time` 타입은 문서에 없어 최선 노력. LangChain 등은 인터페이스 미확인이라 전용 코드 없음.
- **사람 답 DB 저장:** `human_answers` 테이블, 마이그레이션 0018(되돌리기 가능, 로그 원문 저장 안 함), `arg/db/human_store.py`, `tests/db/test_human_store.py`. API 는 없음.
- **화면 설계안(구현 전 확인용):** `cloud_bro_4/reports/28_서술형경로_화면_설계안_1118.md`.
- **실제 로그 측정(합의 구성):** A/A 80.9/83.0/83.3%(반복 3 은 22건 미채점), 라벨 변동 6/94, luna-vs-pro4 판정 일치 79.8%·kappa 0.44(합성 95.8%·0.78). `docs/measurements/2026-11-18-real-logs-aa-and-cross.md`.
- **차트 GitHub App 지원:** `api.githubApp`(기본 꺼짐) -> 환경 변수·비밀 마운트·Ingress `/github`. 코드는 이 값을 읽는데 차트에 주입 경로가 없었다(배포 문서 점검 중 발견). 외부 443 egress 는 기존 규칙으로 충분해 추가하지 않았다. `tests/test_helm_chart.py` 4개 추가.
- **실데이터 게이트 세트(50건) A/A:** correctness 80.7/79.3/81.3%(범위 2.0%p), 라벨 변동 14/150, macro 범위 2.8%p. `docs/measurements/2026-11-19-real-gate-set-aa.md`. 워크플로 연결은 하지 않음(서버 승인 전 `not_ready` 처리 방침 결정 대기).

## 2026-11-20 클러스터 안 LiteLLM 게이트웨이 (이슈 #324 의 인프라 부분)
- 차트 `gateway.litellm`(기본 꺼짐): Deployment·Service·ConfigMap·NetworkPolicy, 게이트웨이 주소와 API·Job 네트워크 정책 자동 연결(직접 지정한 값이 우선). 시험 `tests/test_helm_chart.py` 6개 추가(63개 통과).
- 로컬 도커로 확인: 차트의 보안 제약 아래 기동, 한 게이트웨이에 Upstage+OpenAI 를 등록해 사전 검증 3/3 통과, `arg run --cross-judge gpt-6-luna` 에서 `cross_status=ok`·`same_provider=False`. 운영 적용은 하지 않음. 상세 `docs/model-gateway.md` 8절.
- Zadara 값에서 GitHub App 교차 모델을 `solar-mini4` 로 명시(기본 luna 는 현재 운영 게이트웨이에서 사전 검증이 멈춘다).


## 2026-11-20 모델·제공사 설정 백엔드 (이슈 #324, 화면 제외)
- `arg/secretbox.py`(키 암호화), `arg/netguard.py`(SSRF 방어), 테이블 `llm_providers`·`llm_model_roles`(마이그레이션 0019), `arg/llm/`(종류·서비스), `/v1/llm` API(관리자만, 감사). 교차 판정 용도는 `RunRequest.cross_judge` 로 다음 실행부터 적용(지정 없으면 Helm 값).
- 시험 39개(`tests/test_llm_providers.py`, `tests/api/test_llm_routes.py`). 의존성 `cryptography==50.0.2` 추가(`requirements.lock`, `pyproject.toml`).
- 한계: LiteLLM 과 동기화하지 않음(DB 모드 인프라 선행), 화면 없음(설계안 확인 대기), 실제 제공사 호출 확인 없음. `docs/llm-providers.md`.


## 2026-12-24 공개 준비: 처음 온 사용자의 설치 경로와 CI 러너

새로 받은 저장소에서 문서대로 따라 하고, 화면은 실제 브라우저로 열어 확인했다. 자동 점검(`e2e.py`)은 API 만 부르므로 아래 화면·설치 결함을 잡지 못했다.

| 발견 | 원인 | 고침 |
|---|---|---|
| `try_it.py` 로 띄운 화면에 로그인할 수 없다 | 로그인 화면이 토큰을 받지 않게 바뀌었는데(#113) 안내는 토큰을 붙여 넣으라고 했다. 웹과 API 의 포트가 달라 로그인 쿠키도 막혔다 | 관리자 계정을 만들어 주고, 웹이 `/v1`·`/auth` 를 API 로 넘긴다(로컬 전용) |
| 로컬 Helm 설치의 화면이 실제 콘솔이 아니라 정적 데모다 | 웹 이미지를 API 주소 없이 빌드하면 데모 모드가 됐다 | 기본값을 `/`(같은 주소)로 바꿨다. 이미지 하나를 어느 주소에서나 쓴다 |
| 차트 기본값(번들 DB + NetworkPolicy)으로 설치하면 API 가 DB 에 닿지 못한다 | DB egress 가 네임스페이스 `arg-data` 로 고정, 마이그레이션 정책이 Job 보다 먼저 지워짐, 관리자 생성 Job 의 DB 접속 미허용 | 릴리스 네임스페이스를 쓰고, 정책을 Job 과 같은 단계에 두고, 허용 목록에 넣었다 |
| PR 평가 템플릿이 게이트 단계에서 실패한다 | `arg compare --out` 이 `--out-dir` 로 줄임 해석되어 폴더를 만들었다 | 템플릿을 고치고 `compare` 의 줄임 해석을 껐다 |

- 시험: `tests/test_public_repo.py`, `tests/test_helm_chart.py`, `frontend/src/apiMode.test.ts`.
- 서버 1대 설치 문서 `docs/cloud/quickstart.md` 와 값 `deploy/providers/k3s/` 를 더했다.
- PR·시험 워크플로를 GitHub 호스티드 러너로 옮기고 운영 노드의 러너를 없앴다(`docs/ci-runner.md`). 외부 액션은 커밋으로 고정했다.
- 전체 기록(커밋 516개, 이슈·PR·댓글, Actions 로그 281건·산출물 107건)을 gitleaks 로 검사했다. 실제 비밀값은 없었다(시험용 가짜 키, 이미지 태그만 잡힘).
- 러너 사고(#501) 요약: 시험용 앱이 FastAPI 전역 캐시에 남아 pytest 메모리가 커졌고, swap 이 없는 운영 노드가 멈춰 운영 파드가 재시작했다. `tests/api/conftest.py` 가 시험마다 캐시를 비운다.

## 2026-12-24 공개

- 라이선스를 Apache-2.0 으로 정했다(`LICENSE`, `NOTICE`, `docs/license-notes.md`).
- 다른 프로젝트(founder-skill)를 평가한 이슈 105건과 `docs/evaluations/founder-skill/` 를 공개 전에 뺐다. 모두 닫힌 상태였고 ARG 의 미해결 항목은 없었다. 문서는 git 기록에 남아 있다.
