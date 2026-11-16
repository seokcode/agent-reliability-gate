# 유사 도구 대비 차별점 검증 (이슈 #166, #186)

확인일: **2026-11-16**. 이 문서는 공식 문서·공식 저장소만 근거로 합니다. 블로그, 비교 글, 모델 기억은 근거로 쓰지 않았습니다.

## 읽는 법

- 표의 모든 행에 출처 URL과 확인일이 있습니다.
- **미확인**은 "없다"가 아닙니다. 확인한 공식 문서에서 찾지 못했다는 뜻입니다. 미확인 항목을 근거로 "다른 도구는 못 한다"고 쓰면 안 됩니다.
- 원문은 문장 단위로 옮기지 않고 요약했습니다.
- ARG 쪽 서술은 이 저장소의 문서와 코드(`README.md`, `docs/metrics-decision-map.md`, `docs/judges.md`, `docs/small-drop.md` 등)에 근거합니다. ARG는 전부 `Preview`(로컬·단일 노드 K3s 검증) 단계입니다.
- 범위 밖: 가격, 성능, 사용자 수, 도구의 최신 로드맵.

## 1. 한눈에 보는 비교

각 칸은 아래 도구별 표(§3)의 요약입니다. **있음** = 문서로 확인, **부분** = 일부만 또는 조건부, **미확인** = 문서에서 못 찾음, **해당 없음** = 비교 대상이 다른 종류의 도구.

| 항목 | ARG | promptfoo | DeepEval (+Confident AI) | Braintrust | LangSmith | Langfuse | Code Scanning (CodeQL) | Semgrep | CodeRabbit |
|---|---|---|---|---|---|---|---|---|---|
| CI의 전/후(base/head) 회귀 비교 | 있음 | 부분 | 부분 | 있음 | 부분 | 있음(레시피) | 있음(코드 diff) | 있음(코드 diff) | 해당 없음 |
| 변동·노이즈 처리 | 있음(흔들림 범위+부트스트랩) | 부분(`--repeat`) | 부분(`-r`, `flaky`) | 부분(`trialCount`) | 부분(`num_repetitions`) | 미확인 | 미확인 | 미확인 | 미확인 |
| 승인/`not_ready` 의미 | 있음 | 미확인 | 부분(거버넌스 게이트) | 미확인 | 미확인 | 부분(권장 패턴) | 미확인 | 미확인 | 부분(반대 방향) |
| 사람 검토 큐 | 있음 | 부분(출력별 평점) | 있음(Confident AI) | 있음 | 있음 | 있음 | 미확인 | 미확인 | 미확인 |
| LLM 판정 신뢰도 신호 | 있음 | 부분(파싱 실패=실패) | 있음(Confident AI) | 미확인 | 있음 | 있음(분석 화면) | 해당 없음 | 해당 없음 | 미확인 |
| PR 게이팅 | 있음 | 부분 | 있음(종료 코드) | 부분 | 부분 | 있음 | 있음 | 있음 | 있음 |
| 자체 호스팅 | 있음(Preview) | 부분(운영 비권장) | 있음(Confident AI는 별도 안내) | 부분(데이터 플레인만) | 부분(Enterprise 부가) | 있음 | 부분(GHES) | 부분(CE만) | 부분(Enterprise 500석 이상) |
| 라이선스 | **미정**(LICENSE 파일 없음) | MIT | Apache-2.0 | SDK Apache-2.0, 플랫폼 미확인 | SDK MIT, 플랫폼 미확인 | MIT(+ee 별도) | CLI는 CodeQL 약관 | 엔진 LGPL-2.1, 규칙 별도 | 미확인 |

대표 출처(상세는 §3): promptfoo <https://www.promptfoo.dev/docs/integrations/github-action/> · DeepEval <https://deepeval.com/docs/evaluation-unit-testing-in-ci-cd> · Braintrust <https://www.braintrust.dev/docs/evaluate/run-in-ci> · LangSmith <https://docs.langchain.com/langsmith/evaluation> · Langfuse <https://langfuse.com/docs/evaluation/experiments/experiments-ci-cd> · Code Scanning <https://docs.github.com/en/code-security/code-scanning/managing-code-scanning-alerts/triaging-code-scanning-alerts-in-pull-requests> · Semgrep <https://semgrep.dev/docs/semgrep-ci/overview> · CodeRabbit <https://docs.coderabbit.ai/pr-reviews/pre-merge-checks> (모두 확인일 2026-11-16)

## 2. ARG 기준선 (비교의 왼쪽 열)

| 항목 | ARG가 하는 일 | 근거(저장소 내) |
|---|---|---|
| 전/후 비교 | `arg run`을 base/head로 돌려 `arg compare`·`arg gate`로 지표별 변화량을 판정한다 | `README.md`, `docs/metrics-decision-map.md` |
| 노이즈 | 품질 지표의 허용 오차는 `max(반복 편차의 2배, 케이스 1건 분량)`이다. correctness 작은 하락은 짝지은 부트스트랩 95% 구간으로 다시 본다(케이스 30건 미만이면 적용 안 함) | `docs/metrics-decision-map.md` 5절, `docs/small-drop.md` |
| 비교 불가 | 데이터셋 지문, 러너, 판정 모델 별칭·응답 식별자, 판정 프롬프트, 반복 횟수가 다르면 `comparable: false`로 fail | `docs/metrics-decision-map.md` 0절, `docs/judges.md` |
| 승인·`not_ready` | 데이터셋 지문과 임계값이 승인되지 않았으면 `not_ready`(종료 코드 1). 필수 지표 누락은 승인 전에도 fail | `README.md`, `docs/metrics-decision-map.md` |
| 사람 검토 큐 | API에 검토 큐가 있다. 메인·교차 판정이 갈리면 기본은 사람 검토로 보낸다 | `README.md`, `docs/judges.md` |
| 판정 신뢰도 신호 | 출력 잘림(`output_truncated`)과 형식 오류(`format_error`)를 오답과 분리하고, 잘림 비율을 경고한다. `evidence_combined`에는 판정 모델이 섞인 비율 `judge_share`를 붙인다 | `docs/judge-special.md`, `docs/model-comparison.md`, `docs/judges.md` |
| 교차 판정 | 기본 메인 `solar-pro4`, 교차 `gpt-6-luna`(제공사가 다름). 측정한 오판 포착률은 49.3%이며 정답 세트 일부는 모델이 판정했다 | `docs/judges.md` |
| PR 점검·취약점 | `arg pr-check`(체크리스트), `arg scan`/`scan-compare`(Trivy base/head 비교) | `docs/pr-checklist.md`, `docs/vuln-scan.md` |
| 자체 호스팅 | Helm 차트, PostgreSQL. 로컬 k3d와 Zadara 단일 노드 K3s에서 E2E 확인. HA·멀티 노드 미검증 | `README.md` |
| 라이선스 | **저장소에 LICENSE 파일이 없다.** Apache-2.0은 제안안이고 권리 확인이 끝나지 않았다 | `docs/license-notes.md`, `README.md` |

## 3. 도구별 확인 결과

### 3.1 promptfoo

| 항목 | 확인 결과 | 출처 | 확인일 |
|---|---|---|---|
| 전/후 회귀 비교(CI) | 공식 GitHub Action이 프롬프트 파일이 바뀐 PR에서 전/후 평가를 돌리고 결과 링크를 PR에 올린다. 저장된 base 결과와 head를 비교하는 방식인지는 문서에 없다(미확인) | <https://www.promptfoo.dev/docs/integrations/github-action/> | 2026-11-16 |
| 변동·노이즈 | `--repeat <n>`으로 각 테스트를 n번 돈다. 반복 결과로 허용 오차나 신뢰구간을 계산한다는 설명은 미확인. OpenAI 기본 채점기는 temperature 0이고, 다른 채점기는 직접 고정해야 한다 | <https://www.promptfoo.dev/docs/usage/command-line/>, <https://www.promptfoo.dev/docs/configuration/expected-outputs/model-graded/llm-rubric/> | 2026-11-16 |
| 승인/`not_ready` | 해당 상태는 미확인. 종료 코드 100은 실패 케이스가 있거나 `PROMPTFOO_PASS_RATE_THRESHOLD` 아래일 때 나온다 | <https://www.promptfoo.dev/docs/usage/command-line/> | 2026-11-16 |
| 사람 검토 큐 | 웹 UI에서 출력별로 통과/실패/점수/코멘트/검토 표시를 남길 수 있다. 할당·진행 추적이 있는 큐는 미확인 | <https://www.promptfoo.dev/docs/usage/web-ui/> | 2026-11-16 |
| 판정 신뢰도 신호 | 채점기의 전송·파싱 실패는 실패로 보고하고, 부정(not) 단언에서도 통과로 뒤집지 않는다. 채점기-사람 일치도, 출력 잘림 신호는 미확인 | <https://www.promptfoo.dev/docs/configuration/expected-outputs/model-graded/llm-rubric/> | 2026-11-16 |
| PR 게이팅 | CI 가이드의 게이트는 `--fail-on-error` 또는 결과 JSON을 `jq`로 읽는 스크립트다. 필수 체크로 막는 설정은 사용자가 구성한다 | <https://www.promptfoo.dev/docs/integrations/ci-cd/> | 2026-11-16 |
| 자체 호스팅 | Docker 이미지와 실험적 Helm 차트가 있다. 문서가 운영 용도는 권장하지 않는다(SQLite, 복제본 1개, 인증·RBAC 없음). 별도 Enterprise On-Prem이 있다 | <https://www.promptfoo.dev/docs/usage/self-hosting/>, <https://www.promptfoo.dev/docs/enterprise/> | 2026-11-16 |
| 라이선스 | MIT (저장소 LICENSE 파일) | <https://github.com/promptfoo/promptfoo/blob/main/LICENSE> | 2026-11-16 |

### 3.2 DeepEval (오픈소스) + Confident AI (상용 플랫폼)

| 항목 | 확인 결과 | 출처 | 확인일 |
|---|---|---|---|
| 전/후 회귀 비교(CI) | `deepeval test run`이 CI에서 도는 pytest 방식이다. 회귀 비교는 Confident AI에서 "공식(official) 테스트 실행"을 지정하면 이후 실행이 그것과 비교된다(`CONFIDENT_API_KEY` 필요). 로컬만으로 base/head를 비교하는 기능은 미확인 | <https://deepeval.com/docs/evaluation-unit-testing-in-ci-cd>, <https://deepeval.com/docs/evaluation-flags-and-configs> | 2026-11-16 |
| 변동·노이즈 | `-r <n>`으로 케이스별 반복. 임계값 경계에서 오락가락하는 케이스를 `flaky=True`로 표시하면 실패해도 CI를 깨지 않고 경고만 남긴다. 표본 크기 기반 허용 오차는 미확인 | <https://deepeval.com/docs/evaluation-flags-and-configs>, <https://deepeval.com/docs/evaluation-unit-testing-in-ci-cd> | 2026-11-16 |
| 승인/`not_ready` | Confident AI 거버넌스 정책 게이트(`confident-ai gate`)는 정책이 실패하거나 **평가할 수 없을 때** 종료 코드 1을 낸다. 중요도 Low 항목은 실패·오류·데이터 없음이어도 막지 않는다. 사람이 임계값·데이터셋을 승인하는 절차는 미확인 | <https://www.confident-ai.com/docs/ai-governance/policies/gate-deployments-in-ci-cd> | 2026-11-16 |
| 사람 검토 큐 | Confident AI에 주석(annotation) 큐가 있다. 오픈소스 DeepEval 단독으로는 해당 없음(미확인) | <https://www.confident-ai.com/docs/human-in-the-loop/annotation-queues> | 2026-11-16 |
| 판정 신뢰도 신호 | Confident AI의 Alignment 화면이 지표 판정과 사람 판단의 일치율, 혼동 행렬(너무 엄격/너무 느슨)을 보여 주고, 어떤 지표를 게이트에 쓸 만한지 정하는 데 쓰라고 안내한다. 오류 케이스는 `ignore-errors`로 건너뛰고 보고한다. 출력 잘림 신호는 미확인 | <https://www.confident-ai.com/docs/human-in-the-loop/eval-alignment>, <https://deepeval.com/docs/evaluation-flags-and-configs> | 2026-11-16 |
| PR 게이팅 | 임계값 미달이면 단언이 실패해 빌드가 빨개진다. PR 코멘트 게시는 미확인 | <https://deepeval.com/docs/evaluation-unit-testing-in-ci-cd> | 2026-11-16 |
| 자체 호스팅 | DeepEval은 로컬·CI에서 단독 실행된다. Confident AI는 고객 클라우드(AWS·Azure·GCP)에 Docker로 배포할 수 있다고 안내한다. 조건·비용은 미확인 | <https://www.confident-ai.com/docs> | 2026-11-16 |
| 라이선스 | DeepEval: Apache-2.0 (저장소 LICENSE.md). Confident AI 약관: 미확인 | <https://github.com/confident-ai/deepeval/blob/main/LICENSE.md> | 2026-11-16 |

### 3.3 Braintrust

| 항목 | 확인 결과 | 출처 | 확인일 |
|---|---|---|---|
| 전/후 회귀 비교(CI) | 공식 GitHub Action(`braintrustdata/eval-action`)이 PR에 결과 코멘트를 만들거나 갱신한다. 비교 화면은 기준(baseline) 실험을 정하면 케이스별 점수 차이와 개선/회귀를 보여 주고, 기준이 없으면 같은 브랜치의 최근 실험을 자동 선택한다 | <https://www.braintrust.dev/docs/evaluate/run-in-ci>, <https://www.braintrust.dev/docs/evaluate/compare-experiments>, <https://github.com/braintrustdata/eval-action> | 2026-11-16 |
| 변동·노이즈 | `trialCount`로 입력마다 여러 번 돌려 집계한다. 유의성 검정·허용 오차는 미확인 | <https://www.braintrust.dev/docs/reference/sdks/typescript> | 2026-11-16 |
| 승인/`not_ready` | 미확인. CLI는 평가가 예외를 던질 때만 비정상 종료하고, 실패 기준은 사용자 정의 reporter로 정한다 | <https://www.braintrust.dev/docs/evaluate/run-in-ci> | 2026-11-16 |
| 사람 검토 큐 | 사람 검토용 점수 설정과, 검토 작업을 배정·필터·추적하는 기능이 있다 | <https://www.braintrust.dev/docs/annotate/human-review> | 2026-11-16 |
| 판정 신뢰도 신호 | 미확인(채점기-사람 일치도, 잘림·파싱 신호 모두 확인한 문서에 없음) | <https://www.braintrust.dev/docs/evaluate/write-scorers> | 2026-11-16 |
| PR 게이팅 | PR 코멘트는 있다. 병합 차단은 종료 코드/reporter로 구성한다 | <https://www.braintrust.dev/docs/evaluate/run-in-ci> | 2026-11-16 |
| 자체 호스팅 | 고객이 데이터 플레인을 운영하고, UI·인증·업데이트는 Braintrust가 관리하는 구조다. 새 조직에는 BYOC를 안내한다 | <https://www.braintrust.dev/docs/admin/self-hosting> | 2026-11-16 |
| 라이선스 | SDK는 Apache-2.0, eval-action은 MIT(저장소 라이선스 필드). 플랫폼 약관은 미확인 | <https://github.com/braintrustdata/braintrust-sdk>, <https://github.com/braintrustdata/eval-action> | 2026-11-16 |

### 3.4 LangSmith

| 항목 | 확인 결과 | 출처 | 확인일 |
|---|---|---|---|
| 전/후 회귀 비교(CI) | 실험 비교 화면에서 회귀·개선을 볼 수 있다. pytest 연동은 테스트 통과/실패를 LangSmith에 기록한다. PR에서 base/head를 자동 비교해 올리는 기능은 미확인 | <https://docs.langchain.com/langsmith/compare-experiment-results>, <https://docs.langchain.com/langsmith/pytest> | 2026-11-16 |
| 변동·노이즈 | `num_repetitions`로 예시마다 반복 실행해 LLM 출력의 변동을 줄인다. 유의성·허용 오차는 미확인 | <https://docs.langchain.com/langsmith/repetition> | 2026-11-16 |
| 승인/`not_ready` | 미확인 | <https://docs.langchain.com/langsmith/evaluation> | 2026-11-16 |
| 사람 검토 큐 | 단일 실행 큐와 두 출력을 나란히 비교하는 pairwise 큐가 있고, 평가 기준(rubric)을 지정한다 | <https://docs.langchain.com/langsmith/annotation-queues> | 2026-11-16 |
| 판정 신뢰도 신호 | "Align Evaluator": 사람이 라벨링한 예시에 LLM 판정 프롬프트를 돌려 일치율(alignment score)을 보며 프롬프트를 고친다 | <https://docs.langchain.com/langsmith/improve-judge-evaluator-feedback> | 2026-11-16 |
| PR 게이팅 | 내장 PR 게이트는 미확인. pytest 실패로 CI를 막는 방식은 가능 | <https://docs.langchain.com/langsmith/pytest> | 2026-11-16 |
| 자체 호스팅 | Enterprise 플랜의 부가 기능이고 라이선스 키가 필요하다 | <https://docs.langchain.com/langsmith/self-hosted> | 2026-11-16 |
| 라이선스 | SDK는 MIT(저장소 라이선스 필드). 플랫폼 약관은 미확인(자체 호스팅은 라이선스 키 필요) | <https://github.com/langchain-ai/langsmith-sdk> | 2026-11-16 |

### 3.5 Langfuse

| 항목 | 확인 결과 | 출처 | 확인일 |
|---|---|---|---|
| 전/후 회귀 비교(CI) | "CI/CD의 실험" 문서가 데이터셋+실험 스크립트+GitHub Action(`langfuse/experiment-action`) 패턴을 안내한다. 점수가 임계값을 어기면 `RegressionError`를 던진다. 승인된 기준(baseline)과 비교하는 구현 방식도 안내한다. 제품 내장 base/head 비교가 아니라 사용자 스크립트다 | <https://langfuse.com/docs/evaluation/experiments/experiments-ci-cd> | 2026-11-16 |
| 변동·노이즈 | 해당 CI 문서에서 반복 실행·허용 오차 설명은 못 찾았다(미확인) | <https://langfuse.com/docs/evaluation/experiments/experiments-ci-cd> | 2026-11-16 |
| 승인/`not_ready` | 권장 패턴으로, 필요한 케이스 누락·중복 ID·태스크 실패·평가 결과 누락/무효는 통과로 세지 말고 게이트를 실패시키라고 한다. 실패한 실행은 처음이거나 최신이라는 이유로 승인된 기준이 되지 않으며 기준은 명시적으로 검토한다. `not_ready` 같은 이름 붙은 상태 값은 미확인 | <https://langfuse.com/docs/evaluation/experiments/experiments-ci-cd> | 2026-11-16 |
| 사람 검토 큐 | Annotation Queues가 있다 | <https://langfuse.com/docs/evaluation/evaluation-methods/annotation-queues> | 2026-11-16 |
| 판정 신뢰도 신호 | Score Analytics가 서로 다른 LLM 판정 간, 판정과 사람 주석 간 일치(Cohen's kappa, Pearson 등)를 보여 준다. 실행 중 판정이 갈리면 사람에게 보내는 동작은 미확인. 잘림·파싱 신호는 미확인 | <https://langfuse.com/docs/evaluation/evaluation-methods/score-analytics> | 2026-11-16 |
| PR 게이팅 | Action이 PR에 코멘트를 달고(토큰 필요), 스크립트 실패로 체크가 실패한다 | <https://langfuse.com/docs/evaluation/experiments/experiments-ci-cd> | 2026-11-16 |
| 자체 호스팅 | Docker와 Helm 등으로 자체 호스팅한다. 일부 부가 기능은 라이선스 키(EE)가 필요하다 | <https://langfuse.com/self-hosting> | 2026-11-16 |
| 라이선스 | 핵심은 MIT. `ee/` 등 지정 디렉터리는 별도 라이선스 | <https://github.com/langfuse/langfuse/blob/main/LICENSE> | 2026-11-16 |

### 3.6 GitHub Code Scanning (CodeQL)

코드 정적 분석 도구라 LLM 평가 도구와 같은 종류가 아닙니다. ARG의 `scan-compare`·`pr-check`와 비교하는 용도입니다.

| 항목 | 확인 결과 | 출처 | 확인일 |
|---|---|---|---|
| 전/후 회귀 비교(CI) | PR의 "Code scanning results" 체크가 변경된 줄에 생긴 새 경고를 주석으로 보여 준다. 대화 탭과 Files changed 탭에서도 diff 안의 경고를 본다 | <https://docs.github.com/en/code-security/code-scanning/managing-code-scanning-alerts/triaging-code-scanning-alerts-in-pull-requests> | 2026-11-16 |
| 변동·노이즈 | 미확인(LLM 평가가 아니므로 해당 가능성이 낮다는 것은 추정) | 위와 같음 | 2026-11-16 |
| 승인/`not_ready` | 규칙 세트(ruleset)의 "필요 도구와 경고 임계값": 도구별로 경고 수준(Errors/Warnings)과 보안 심각도(Critical/High 이상/Medium 이상/All)를 정해 병합을 막는다. 결과가 없을 때의 처리는 미확인 | <https://docs.github.com/en/code-security/code-scanning/managing-your-code-scanning-configuration/set-code-scanning-merge-protection> | 2026-11-16 |
| 사람 검토 큐 | 미확인(경고를 닫을 때 사유를 고르는 기능은 있으나 검토 큐인지는 확인 못 함) | <https://docs.github.com/en/code-security/code-scanning/managing-code-scanning-alerts/triaging-code-scanning-alerts-in-pull-requests> | 2026-11-16 |
| 판정 신뢰도 신호 | 해당 없음(LLM 판정이 아님). Copilot Autofix는 LLM 제안이며 사람이 평가해야 한다고 안내 | 위와 같음 | 2026-11-16 |
| PR 게이팅 | 위 병합 보호 규칙 세트 | <https://docs.github.com/en/code-security/code-scanning/managing-your-code-scanning-configuration/set-code-scanning-merge-protection> | 2026-11-16 |
| 자체 호스팅 | 문서가 GitHub Enterprise Server를 지원 저장소 유형으로 든다(GitHub Code Security 필요) | 위와 같음 | 2026-11-16 |
| 라이선스 | CodeQL CLI는 GitHub CodeQL 약관: 학술 연구·시연, 그리고 OSI 승인 라이선스의 오픈소스 코드베이스 분석(GitHub.com에 있을 때 CI 포함)만 허용한다. 그 밖의 CI 사용과 비오픈소스 코드베이스 분석은 이 약관이 허용하지 않는다. 쿼리 저장소는 MIT | <https://github.com/github/codeql-cli-binaries/blob/main/LICENSE.md> | 2026-11-16 |

### 3.7 Semgrep

| 항목 | 확인 결과 | 출처 | 확인일 |
|---|---|---|---|
| 전/후 회귀 비교(CI) | diff-aware 스캔: 기준(baseline) 커밋 전후를 비교해 그 이후 커밋이 새로 만든 결과만 보고한다. PR·MR에서 이 방식으로 돈다 | <https://semgrep.dev/docs/semgrep-ci/overview> | 2026-11-16 |
| 변동·노이즈 | 미확인(비LLM 정적 분석이라 해당 가능성이 낮다는 것은 추정). 규칙별 무시율을 보여 주는 화면은 있다 | <https://semgrep.dev/docs/semgrep-code/policies> | 2026-11-16 |
| 승인/`not_ready` | 규칙 모드 Monitor / Comment / Block. 미측정 상태는 미확인 | <https://semgrep.dev/docs/semgrep-code/policies> | 2026-11-16 |
| 사람 검토 큐 | 미확인 | <https://semgrep.dev/docs/semgrep-ci/overview> | 2026-11-16 |
| 판정 신뢰도 신호 | 해당 없음(LLM 판정이 아님) | — | 2026-11-16 |
| PR 게이팅 | Block 모드(플랫폼)와 CI 종료 코드 | <https://semgrep.dev/docs/semgrep-code/policies> | 2026-11-16 |
| 자체 호스팅 | 오픈소스 구성요소만으로 만드는 단독 CI 구성을 안내한다(`semgrep scan`). Semgrep Code는 독점 확장이다 | <https://semgrep.dev/docs/semgrep-ci/running-semgrep-ci-without-semgrep-cloud-platform>, <https://semgrep.dev/docs/licensing> | 2026-11-16 |
| 라이선스 | CE 엔진은 LGPL-2.1. semgrep-rules의 규칙은 Semgrep Rules License v1.0이고 내부 업무용으로만 쓸 수 있으며 경쟁 제품·SaaS에는 쓸 수 없다 | <https://semgrep.dev/docs/licensing> | 2026-11-16 |

### 3.8 CodeRabbit

| 항목 | 확인 결과 | 출처 | 확인일 |
|---|---|---|---|
| 전/후 회귀 비교(CI) | 해당 없음(PR의 코드 변경을 AI가 검토하는 도구이며 에이전트 출력의 base/head 평가가 아니다) | <https://docs.coderabbit.ai/pr-reviews/pre-merge-checks> | 2026-11-16 |
| 변동·노이즈 | 미확인 | 위와 같음 | 2026-11-16 |
| 승인/`not_ready` | 사전 병합 점검(pre-merge checks)은 off / warning(기본) / error 모드다. error는 자동 승인과 함께 쓸 때 병합을 막는다. **"판단 불가(inconclusive)" 결과는 PR을 막지 않는다.** ARG의 `not_ready`(모르면 막음)와 반대 방향이다 | <https://docs.coderabbit.ai/pr-reviews/pre-merge-checks> | 2026-11-16 |
| 사람 검토 큐 | 미확인 | 위와 같음 | 2026-11-16 |
| 판정 신뢰도 신호 | 미확인 | 위와 같음 | 2026-11-16 |
| PR 게이팅 | 자연어로 쓴 사용자 정의 점검(Team 플랜 이상)을 AI가 판정하고, error 모드에서 병합을 막을 수 있다. 곧 **LLM 판정만으로 차단하는 구성이 문서화되어 있다** | 위와 같음 | 2026-11-16 |
| 자체 호스팅 | Enterprise 고객 중 500석 이상에게 제공 | <https://docs.coderabbit.ai/self-hosted/overview> | 2026-11-16 |
| 라이선스 | 미확인(상용 서비스로 보이나 라이선스 조항은 확인하지 못함) | <https://docs.coderabbit.ai/> | 2026-11-16 |

### 3.9 목록 밖에서 발견한 것 (참고)

공식 비교 대상은 아니지만 "짝지은 통계 검정으로 PR을 막는" 도구가 이미 있습니다. 둘 다 README만 읽었고 소스는 읽지 않았습니다.

| 도구 | 확인 결과 | 활동성 | 출처 | 확인일 |
|---|---|---|---|---|
| multivon-ai/eval-action | PR 코멘트에 Wilson 신뢰구간, McNemar p값, 비용을 싣고 게이트 판정을 낸다. main 기준 비교 | 별 0, 2026-09-16 마지막 push, 라이선스 "other" | <https://github.com/multivon-ai/eval-action> | 2026-11-16 |
| responsibleai/assert-ai-action | 짝지은 이진 McNemar 검정으로 안전 회귀를 게이트하고 캐시된 기준과 비교한다 | 별 1, 2026-11-03 마지막 push, MIT | <https://github.com/responsibleai/assert-ai-action> | 2026-11-16 |

## 4. ARG의 실제 차별점 (근거가 있는 것만, 최대 5개)

각 항목은 "ARG가 한다"는 근거(저장소 문서·코드)와 "조사한 공식 문서에서 같은 것을 확인하지 못했다"는 점을 함께 적습니다. 후자는 "다른 도구는 못 한다"가 아닙니다.

1. **승인 상태와 결합된 `not_ready`.** 데이터셋 지문과 임계값을 사람이 승인하기 전에는 지표 위반이 있어도 차단하지 않고 `not_ready`로 막으며, 필수 지표 누락은 승인 전에도 fail이다. 단, "측정 못 하면 막는다" 자체는 Langfuse의 권장 패턴과 Confident AI 게이트에도 있다(§3.2, §3.5). ARG만의 부분은 **이름 붙은 상태 값 + 지문·임계값 승인 절차를 한 제품이 제공**하는 조합이다.
2. **흔들림 범위를 판정에 내장하고, 비교 불가를 fail로 만든다.** 허용 오차를 반복 편차와 케이스 수에서 계산하고, 작은 하락은 짝지은 부트스트랩으로 재검토한다. 판정 모델 응답 식별자·프롬프트·데이터셋 지문이 다르면 점수 비교 자체를 거부한다. 조사한 8개 도구 문서에서는 반복 실행·`flaky` 표시까지만 확인했다. 단 제3자 소형 도구는 McNemar 검정을 이미 한다(§3.9).
3. **점수 신뢰도 신호를 판정에 반영한다.** 출력 잘림과 형식 오류를 오답과 분리해 세고, 잘림 비율이 높으면 정답률이 모델 실력이 아닐 수 있다고 경고하며, 판정 모델이 섞인 지표에는 `judge_share`를 붙인다. 조사한 문서에서 같은 종류의 신호는 확인하지 못했다(promptfoo는 파싱 실패를 실패로 처리하는 수준).
4. **실행 중 교차 판정과 사람 검토로의 라우팅.** 제공사가 다른 교차 판정자와 갈리면 기본으로 사람 검토 큐로 보내고, 재검토 규칙의 부작용(오판 포착률 28.5% → 3.1%)을 측정해 기본을 끈 상태로 두었다. Langfuse·LangSmith·Confident AI는 판정-사람 또는 판정-판정 일치도를 **사후 분석**으로 보여 주며, 실행 중 갈림을 큐로 보내는 동작은 확인하지 못했다.
5. **시드 고정·오라클 확정 케이스 생성.** 같은 시드면 바이트 단위로 같은 케이스를 만들고 정답은 코드가 정한다(`docs/generated-eval.md`, C++ `std::mt19937`과 같은 수열). EvalGate는 JSON 스키마에서 시드로 무작위 fixture를 만들지만 정답(오라클)이 없고 uuid 필드는 시드와 무관하다(§5). promptfoo·DeepEval의 데이터셋 생성은 문서상 LLM 기반이며 시드 고정은 확인하지 못했다.

## 5. 우리가 하면 안 되는 주장

| 쓰면 안 되는 문장 | 이유 |
|---|---|
| "base/head 비교를 하는 도구는 ARG뿐이다" | Braintrust(기준 실험 비교), Langfuse(승인된 기준 비교 패턴), promptfoo(전/후 평가 Action), Confident AI(공식 실행 비교), Semgrep·Code Scanning(코드 diff)이 한다 |
| "LLM 판정만으로 막는 도구는 없다 / ARG는 절대 그렇게 안 한다" | CodeRabbit의 error 모드와 promptfoo의 `llm-rubric` 단언은 LLM 판정으로 실패를 만든다. ARG의 기본 정책에서 fail을 낼 수 있는 지표가 규칙 기반 3개일 뿐이다. 정책에 규칙을 추가할 수 있으므로(`docs/metrics-decision-map.md` 감사 사실 2), 판정 모델 지표에 fail 규칙을 둘 수 없다는 근거는 없다(이 조사에서 시험하지 않음) |
| "미측정이면 막는 것은 ARG만의 설계다" | Langfuse 권장 패턴, Confident AI 게이트가 비슷하다. CodeRabbit은 반대로 inconclusive를 통과시킨다 |
| "노이즈를 고려하는 것은 ARG뿐이다" | 반복 실행은 promptfoo·DeepEval·Braintrust·LangSmith에 있고, 통계 검정 기반 게이트도 제3자에 있다 |
| "사람 검토 큐는 ARG 고유 기능이다" | LangSmith, Langfuse, Braintrust, Confident AI에 있다 |
| "판정 신뢰도를 측정하는 것은 ARG뿐이다" | LangSmith(alignment score), Langfuse(Score Analytics), Confident AI(Alignment)가 있다 |
| "새 취약점만 PR 책임으로 보는 것은 ARG뿐이다" | Semgrep diff-aware 스캔과 Code Scanning PR 주석이 같은 목적이다. ARG는 Trivy 결과를 비교할 뿐이다 |
| "교차 판정이 오판을 잡는다 / 검증됐다" | 측정한 오판 포착률은 49.3%이고, 정답 세트 일부는 사람이 아니라 모델이 판정했다(`docs/judges.md`) |
| "오픈소스(Apache-2.0)" | 저장소에 LICENSE 파일이 없고 라이선스 결정은 미완이다(`docs/license-notes.md`) |
| "프로덕션 준비 / HA" | 모두 `Preview`이고 단일 노드 K3s까지만 검증했다 |
| 미확인 칸을 "경쟁사는 없다"로 바꿔 쓰기 | 미확인은 확인 못 했다는 뜻이다. 가격·성능 비교도 이 조사 범위 밖이다 |

## 6. EvalGate 정독 결과 (이슈 #186)

대상: <https://github.com/AOTP-Ventures/evalgate> (README, `action.yml`, `src/evalgate/` 소스, 테스트 목록). 확인일 2026-11-16. 시험은 돌리지 않았고 소스를 읽었습니다.

### 6.1 활동성과 라이선스

| 항목 | 값 | 출처 |
|---|---|---|
| 라이선스 | MIT (저장소 LICENSE, 2025 AOTP Ventures, LLC) | <https://github.com/AOTP-Ventures/evalgate/blob/main/LICENSE> |
| 별 / 포크 | 1 / 0 (열린 이슈 1) | GitHub API `repos/AOTP-Ventures/evalgate` |
| 생성 | 2025-08-14 | 같음 |
| 마지막 커밋 | 2026-06-15 (웹사이트 이름 변경·README 연도 수정) | `git log` |
| 코드(`src/`, `action.yml`, 테스트) 마지막 변경 | **2025-08-20.** 2025-09 이후 커밋 4건은 모두 웹사이트 | `git log -- src action.yml tests` |
| 릴리스 | v0.1.0(2025-08-17), v0.2.0(2025-08-18), v0.3.0(2025-08-25) | GitHub Releases |

기능 개발은 2025-08 이후 멈춰 있습니다. 보관(archived) 상태는 아닙니다.

### 6.2 기능 대조 (EvalGate vs ARG)

판정 기준: **있음/부분/없음**. EvalGate 칸은 소스 근거를 함께 적습니다.

| 기능 | EvalGate | ARG | 근거(EvalGate) |
|---|---|---|---|
| PR 체크 | 부분: `report --check-run`이 GitHub check run을 만든다(토큰·SHA 필요), step summary에도 기록 | 있음 | `cli.py` report |
| PR 코멘트 | **없음(코드 기준)**: README는 PR 요약을 올린다고 하지만 코멘트를 게시하는 코드가 없다. `report --pr` 옵션은 "(future)"로 표시돼 있고, 설정 키 `pr_comment`는 정의만 있고 다른 곳에서 읽지 않는다 | 있음 | `cli.py`, `config.py` |
| 병합 차단 | 부분: 게이트 실패 시 종료 코드 1, check run `failure`. 브랜치 보호 설정은 사용자가 한다 | 있음 | `cli.py` run |
| 형식·라벨 점검 | 있음: JSON schema, category, required_fields, regex, classification 평가기 | 부분(규칙 기반 correctness·format_compliance) | `evaluators/` |
| 지연·비용 예산 | 부분: `budgets` 평가기가 **fixture의 `meta.latency_ms`·`meta.cost_usd`**를 읽는다(모델 출력이 아니다). 값이 없으면 0으로 처리해 통과한다 | 부분(절대 예산이 아니라 base 대비 증가율 경고. 게이트웨이 응답 기반, 가격 미등록이면 "미측정" 경고) | `latency_cost.py` |
| LLM 판정 | 있음: OpenAI·Anthropic·Azure·로컬, temperature 기본 0.1, 응답 캐시 | 있음 | `llm_judge.py`, `config.py` |
| 판정 응답 파싱 실패 | **조용히 처리**: 점수를 못 읽으면 감성 단어를 찾고, 그래도 없으면 **0.5**를 점수로 쓴다. 호출 예외는 0.0점 | `format_error`·`output_truncated`로 분리해 센다 | `llm_judge.py` |
| 기준(baseline) 비교 | 있음: `origin/main`의 `results.json`과 평가기별 점수 차를 비교. **허용 오차 1e-6**, 즉 어떤 하락도 실패. 기준 파일이 없으면 비교를 건너뛰고 통과 | 있음(흔들림 범위 적용) | `cli.py` run, `store.py` |
| 노이즈 처리(반복·신뢰구간) | **없음** | 있음 | 소스에 해당 코드 없음 |
| 승인·`not_ready` | **없음**: 기준 갱신은 `results.json`을 커밋하는 것이며 별도 승인 절차·상태 값이 없다 | 있음 | `baseline update` |
| 미측정 처리 | 부분: 평가기가 예외를 던지면 게이트 실패(`evaluator_errors`). 알 수 없는 평가기 종류는 경고만 내고 **건너뜀** | 필수 지표 누락은 fail | `cli.py` run |
| 사람 검토 큐 | **없음** | 있음 | 소스에 해당 코드 없음 |
| 교차 판정 | **없음** | 있음 | 소스에 해당 코드 없음 |
| 판정 신뢰도 신호 | **없음**(잘림·파싱·일치도 모두 없음) | 있음 | `llm_judge.py` |
| 비교 불가 검사(데이터셋 지문·판정 모델) | **없음** | 있음 | 소스에 해당 코드 없음 |
| 케이스 생성 | 부분: `generate-fixtures --seed`는 `random.seed`로 스키마 기반 무작위 fixture를 만든다. 정답(오라클)을 만들지 않고, uuid 필드는 `uuid4()`라 시드와 무관 | 있음(시드 고정·오라클) | `fixture_generator.py` |
| 도구 사용·대화 평가 | 있음: tool_usage, conversation, workflow DAG | 부분(`tool_usage`는 비교 경로 밖) | `evaluators/` |
| 자체 호스팅·서버 | 해당 없음: 서버·DB 없이 GitHub Action으로만 돈다. 텔레메트리 기본은 로컬 전용 | 있음 | `action.yml` |
| 취약점·PR 체크리스트 | 없음 | 있음 | — |

### 6.3 결론

- **겉모습은 가장 가깝다.** PR 체크, 기준 대비 점수 차, 형식·라벨·지연·비용 예산, LLM 판정이라는 표면 기능은 ARG와 겹친다. 이 겹치는 부분은 **차별점에서 제외**한다.
- **판정 정책은 훨씬 얇다.** 어떤 하락도 실패이고(노이즈 허용 없음), 기준이 없으면 통과하며, 예산 값이 없으면 0으로 통과하고, 판정 응답을 못 읽으면 0.5점이 된다. 승인 절차·사람 검토·교차 판정·비교 불가 검사가 없다. 이슈 #186이 궁금해한 "미측정 처리와 신뢰도 신호"의 답은 **조용히 통과시키거나 임의 점수를 넣는 쪽**이다.
- **위협 수준은 낮다.** 별 1개, 코드 변경이 2025-08에서 멈춘 상태다. 다만 "비슷한 오픈소스가 없다"고는 쓰지 말 것(MIT 라이선스의 같은 용도 도구가 있다). 이 판단은 소스 정독과 GitHub 메타데이터에 근거하며, EvalGate를 실제로 실행해 보지는 않았다.

## 7. 한계

- 문서 확인은 2026-11-16 시점의 공식 페이지 텍스트 기준이다. 제품은 계속 바뀐다.
- 상용 플랫폼(Braintrust, LangSmith, Confident AI, CodeRabbit)은 로그인 뒤 기능을 볼 수 없어, 공개 문서에 없는 기능은 모두 미확인이다.
- 도구를 실제로 설치해 동작을 시험하지 않았다. "있음"은 문서에 기능이 적혀 있다는 뜻이며 품질을 보증하지 않는다.
- EvalGate 외 도구의 소스는 읽지 않았다(제3자 Action 두 개는 README만).
