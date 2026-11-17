# 직접 만든 것과 연동하는 것: ARG 의 경계

> 10/31 현장 피드백(요점 4)은 "여러 제품이 섞여 있는 것처럼 보인다. 직접 만드는 것과 연동 스택의 경계, 실제 구현을 더 자세히 설명해 달라"고 했다. 이 문서는 **저장소 코드에서 확인한 것만** 적는다. 확인 기준일: 2026-11-18, main. 설계 문서나 발표에서 말한 것은 근거로 치지 않았다.

## 1. 한 장 요약

| 구분 | 무엇 | 위치(코드) |
|---|---|---|
| **직접 만든 것** | 비교(`arg compare`), 정책·결정(`pass/warn/fail/not_ready`), 승인·예외(override), 감사 기록, 권한(RBAC·조직·팀), 모델·프롬프트 버전 기록, 판정 역할(근거 점수·교차 판정·사람 검토 우선순위), PR 점검(`arg pr-check`), 웹 점검·취약점 비교(`web-check`, `scan-compare`), API 서버, 웹 콘솔, 실행기(로컬·Kubernetes Job) | `arg/compare.py`, `arg/policy.py`, `arg/api/*`(`audit.py`, `auth.py`, `rolecomp.py`), `arg/versions.py`, `arg/evidence.py`, `arg/judges.py`, `arg/router.py`, `arg/checklist.py`, `arg/webcheck.py`, `arg/vulnscan.py`, `arg/executors.py`, `frontend/src/` |
| **붙여 쓰는 것** | 모델 호출(OpenAI 호환 게이트웨이), 관측(Langfuse), 평가 라이브러리(DeepEval), 취약점 스캐너(Trivy), 웹 스캐너(ZAP, 선택), 데이터베이스(PostgreSQL), 실행 환경(Kubernetes) | `arg/adapters/model_gateway.py`, `arg/langfuse.py`·`arg/adapters/trace_store.py`, `arg/runner.py`(`deepeval`), `arg/vulnscan.py`(외부 도구), `arg/zapdiff.py`, `arg/db/`, `arg/executors.py` |

## 2. 붙여 쓰는 것을 어떻게 쓰는가 (구현 사실)

- **모델 게이트웨이.** ARG 는 모델을 alias 문자열로 부르고 OpenAI 호환 chat completions 로 HTTP 호출한다. 제공사 전용 코드는 없다(`arg/adapters/model_gateway.py`, `docs/model-gateway.md`). 게이트웨이(예: LiteLLM 프록시)의 키·라우팅·예산·차단은 ARG 가 대신하지 않는다. 키는 사용자가 정한 환경 변수로만 받고 ARG 는 키를 보관하지 않는다(`docs/decisions/2026-11-16-scope.md` 4절).
- **관측(Langfuse).** 표준 라이브러리만 쓴 최소 REST 래퍼(`arg/langfuse.py`)로 trace 존재 확인, 링크 생성, 사람 검토 큐 항목 추가·조회를 한다. 설정하지 않으면 `NullTraceStore` 가 쓰여 trace 전송만 생략되고 핵심 기능은 계속 동작한다(`arg/adapters/trace_store.py`).
- **평가 라이브러리(DeepEval).** 실행기가 근거 판정(GEval 기반 점수)에 쓴다(`arg/runner.py`). 판정 프롬프트와 판정 모델 선택, 점수의 정책 연결은 ARG 쪽 코드다.
- **스캐너(Trivy·ZAP).** ARG 에 포함되지 않은 외부 도구를 사용자가 명시한 경로로 실행하고, 그 보고서를 읽어 정규화한 뒤 base·head **변화**로 판정한다(`arg/vulnscan.py`, `arg/zapdiff.py`). 스캐너 자체는 만들지 않았다.
- **데이터베이스·실행 환경.** 결과·승인·감사는 PostgreSQL 에 저장한다(스키마와 마이그레이션은 ARG 소유: `arg/db/`, `migrations/`). 평가는 Kubernetes Job 또는 로컬 프로세스로 실행한다(`arg/executors.py`의 `KubernetesExecutor`, `LocalExecutor`).

## 3. 데이터가 흐르는 길

```
(CI 또는 사람) arg run --ref base / head      ← 케이스 JSONL, 프롬프트 파일, 모델 alias
   │  모델 호출: OpenAI 호환 게이트웨이 (사용자 키)
   │  근거 판정: DeepEval GEval (판정 모델도 게이트웨이로 호출)
   ▼
결과 JSON (arg-result) ── 응답 본문은 서버에 저장하지 않는다(점수·집계만)
   ▼
arg compare → 지표별 변화·흔들림 범위 ── arg gate(정책) → pass / warn / fail / not_ready
   ▼
PR 코멘트·commit status(`scripts/gate_status.py`) 또는 API 서버(결정·승인·감사 저장) → 웹 콘솔
```

- 응답 본문(에이전트 출력)은 ARG 서버가 저장하지 않는다. 판정 점수와 집계만 올라간다. 본문은 `arg run` 이 만든 raw 파일에 남고 서버 밖에 있다(`arg/rejudge.py` 머리말).
- 서버는 사람이 승인한 데이터셋·정책으로 결정을 내리고 감사 기록을 남긴다.

## 4. 이 경계가 의미하는 것

- ARG 는 **새 대시보드를 대체하지 않는다.** 이미 쓰는 게이트웨이·관측 도구 위에서 "변경 전후를 같은 입력으로 비교해 막는 판정"을 한다.
- 호출 비용은 사용자의 키·게이트웨이에서 나간다. ARG 는 호출·토큰·비용을 **기록하고 상한을 검사**할 뿐 대신 지불하거나 차단하지 않는다(실행 중 상한: `arg/budget.py`, 프로젝트 월 예산: 이슈 #48).

## 5. 아직 정리되지 않은 것

- 어떤 판정 점수를 사람이 믿을 수 있는지(판정기 정확도)는 표본이 작다(`docs/judges.md`).
- 사용자 에이전트(프레임워크 포함) 직접 연결은 없다(`docs/integration-points.md`).
