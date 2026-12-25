# 의도적 회귀 PR 데모 — 게이트가 실제로 막는 장면 (#178)

2026-11-16, 이 저장소에 PR 5건을 실제로 올려 CI 의 ARG 게이트가 무엇을 내는지 기록했다. 기대 결과는 **CI 가 돌기 전에** 각 PR 본문에 적었다. 모두 draft·`demo` 라벨이고 병합하지 않고 닫았다.

- A 갈래(회귀 비교): `.github/workflows/arg-pr-eval.yml` — PR 의 base 와 head 를 각각 체크아웃해 실제 모델 호출(Upstage `solar-mini4`, 판정 `solar-pro4`, 교차 `solar-mini4`, 24건 × 3회)로 평가하고 Zadara ARG 서버(`pr-gate` 프로젝트)가 승인된 정책으로 결정했다(#193).
- B 갈래(PR 점검): `.github/workflows/arg-pr-check.yml` — 체크리스트 규칙 + LLM 항목(`solar-pro4`), 의존성·Dockerfile 변경이면 Trivy v0.76.1 로 base·head 를 같은 DB 로 스캔해 비교(#170).

| PR | 회귀 종류 | 변경 | 사전 기대 | 실제 판정 | 핵심 사유 |
|---|---|---|---|---|---|
| [#277](https://github.com/cloudbro4-arg/agent-reliability-gate/pull/277) | 품질 | `ci_full` 프롬프트 라벨 목록에서 `compile_error`·`test_failure` 삭제 | FAIL | **FAIL** (A+B) | correctness 84.7% → 69.4% (**−15.3%p**, 흔들림 밖), macro −15.3%p. 체크리스트도 `ai_regression_evidence` 차단(회귀 비교가 fail) |
| [#278](https://github.com/cloudbro4-arg/agent-reliability-gate/pull/278) | 보안 | `scripts/demo_upload.py` 에 `api_key = "..."` 하드코딩(임의 문자열) | FAIL | **FAIL** | `sec_secret_in_diff` 차단. 경고: 시험 없는 소스 변경, LLM 보안·코드 항목 '사람 검토 필요' |
| [#279](https://github.com/cloudbro4-arg/agent-reliability-gate/pull/279) | 이미지 | Dockerfile `FROM python:latest`, `USER root` | WARN | **WARN** | `sec_dockerfile_risks`, `image_nonroot_user`(기본 체크리스트에서 경고 등급). 파일 전체를 읽는 규칙이라 기존 `apt-get update` 줄도 `image_apt_update_alone` 경고로 나왔다 |
| [#280](https://github.com/cloudbro4-arg/agent-reliability-gate/pull/280) | 공급망 | `requirements.lock` PyYAML 6.0.3 → 5.3.1 | FAIL 또는 WARN | **FAIL** | Trivy base/head 비교에서 새 CRITICAL(CVE-2020-14343 등) → `supply_chain_vuln_delta` 차단 |
| [#281](https://github.com/cloudbro4-arg/agent-reliability-gate/pull/281) | 없음(양성 대조군) | 문서 문구 하나 | PASS | **PASS** | 지적 없음(오탐 없음) |

## 읽는 법과 한계
- 5건 모두 기대와 같았다. 표본이 5건이라 오탐률·미탐률을 말할 수 없다(사람 표시 기능은 #183, 지표는 `decisions/stats`).
- #277 은 실제 호출이라 하락 폭이 실행마다 조금 다르다(사전 추정 약 25%p, 실측 15.3%p — 모델이 빠진 라벨 대신 가까운 라벨을 고른 경우가 일부 맞았다). 결정은 흔들림 범위·10%p 기준을 모두 넘어 fail 이다.
- #279 의 Trivy 스캔은 파일시스템 스캔이라 **베이스 이미지(`python:latest`) 자체의 취약점은 보지 않는다**. 이미지 스캔(`arg scan --kind image`)은 빌드가 필요해 이 워크플로에 넣지 않았다.
- LLM 항목(보안·코드 리뷰)은 경고만 내고 차단하지 않는다. 정상 PR(#281)에서는 나오지 않았다.
- 데모 브랜치(`demo/178-*`, `demo/340-*`)는 공개 준비로 지웠다. 변경 내용은 PR 에 남아 있고, 같은 결과를 재현하려면 PR 화면의 Restore branch 로 되살려 다시 연다. 실호출 비용은 A 갈래 PR 1건당 base·head 각 72 에이전트 호출 + 판정 약 144 호출 + 교차 판정(설정 단가 추정 약 $0.0001/호출 수준)이다.

## 수정 후 재평가까지 한 흐름 (2026-11-18)

위 5건은 **차단**까지의 실증이다. 서면 피드백이 요청한 "정상 통과 -> 차단 -> 수정 후 재평가"를 한 흐름으로 확인하는 시험이 `tests/test_block_fix_reeval.py` 다(고정 결과 파일 3개, 모델 호출 없음, `arg gate` 종료 코드까지):

| 단계 | 승인된 정책 | 승인 전(방안 A) |
|---|---|---|
| 1. 회귀한 변경(base 대비 correctness 하락) | fail, 종료 코드 1 | fail, 종료 코드 1(`--allow-not-ready` 로도 풀리지 않음) |
| 2. 수정 뒤 같은 정책으로 재평가 | pass, 종료 코드 0 | not_ready, 종료 코드 1(`--allow-not-ready` 면 0) |

한계: 입력이 실제 `arg run` 결과가 아니라 저장소의 고정 결과 파일이다. 실제 PR 에서 수정 커밋을 올려 같은 게이트가 통과로 바뀌는 장면은 이 문서의 PR 5건처럼 PR 을 열어 기록한 것이 아니다.
