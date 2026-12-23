# 팀 정책·평가 템플릿 작성법 (2차 기술검증 피드백 대응, #328~#349)

## 0. 원칙: ARG 는 판단하지 않는다

ARG 는 **통계를 보이고, 팀이 정한 기준을 그대로 적용한다.** 무엇을 검사할지(평가 템플릿), 어느 정도 바뀌면 경고·승인 대기·차단할지(정책), 판정 모델 일치도가 얼마면 믿을지, 경고를 오탐·미탐 통계에 어떻게 셀지는 모두 도입 팀이 정한다. 팀이 정하지 않은 항목은 **예전 동작 그대로**다(값은 보이되 결정에 쓰지 않는다).

| 팀이 정하는 것 | 설정 위치 | 정하지 않으면 |
|---|---|---|
| 무엇을 어떤 증거로 검사하나 | 평가 템플릿 `checks/*.yaml` | 내장 지표만 |
| 지표별 허용 폭·절대 기준·필수 여부 | 정책 `rules` | `policies/default.yaml` 규칙 |
| 경고를 통과시킬지 승인 대기로 둘지 | 정책 `on_warn`, 규칙 `severity: require_approval` | 경고와 함께 통과 |
| 품질 유지 + 비용 감소를 '개선'으로 표시할지 | 정책 `improvement` | 표시 안 함 |
| 판정 모델 일치도(κ) 기준과 미달 시 동작 | 정책 `judge_reliability` | κ 를 보이기만 함 |
| 사람 검토 대기 케이스가 있을 때 동작 | 정책 `human_review` | 보이기만 함 |
| 사람에게 보낼 기준(고위험 범주, 애매한 점수 범위, 교차 판정 갈림) | `arg run --review-config` | 내장 기본값 |
| 관찰 모드에서 평가가 깨졌을 때 | 정책 `observe_integrity` | 기록만(종료 코드 0) |
| 경고를 오탐·미탐 분모 어디에 셀지 | `arg gate-stats --warn-counts-as`, API `?warn_counts_as=` | 양쪽 모두(`both`) |

## 1. LiteLLM 정책 엔진과의 대응

설정 형식과 개념은 LiteLLM(`litellm/proxy/policy_engine`)을 따른다. 엔진을 그대로 쓰지 않는 이유: LiteLLM 정책은 게이트웨이를 지나는 **모델 호출 요청 한 건**에 붙고 범위가 팀·키·모델이다. ARG 가 결정하는 대상은 **PR 의 변경 전후 비교 한 건**이고 범위가 저장소·브랜치·경로다.

| LiteLLM | ARG |
|---|---|
| guardrail | 평가 템플릿(`checks/*.yaml`, `arg/checks.py`) |
| `policies.<p>.inherit` | 정책 `inherit` (깊이 상한 5, 순환은 오류) |
| `guardrails.add / remove` | `rules: {add, remove, override}` |
| pipeline `on_fail` | 규칙 `severity`(`fail` \| `warn` \| `require_approval`), 정책 `on_warn` |
| `policy_attachments`(scope, priority, default) | `attachments.yaml`(repos, branches, paths, tags, priority, default) |
| (없음) | `locked: true` 규칙: 팀이 빼거나 완화할 수 없다 |
| (없음) | `allow_team_observe`: 루트 정책이 허락해야 팀이 observe 를 켤 수 있다 |
| 정책 버전 | 해석된 정책 전체의 지문(`resolved.digest`)과 상속 사슬·평가 템플릿 지문을 결정에 남긴다 |

## 2. 평가 템플릿 (`checks/*.yaml`)

무엇을 어떤 증거로 검사하는지만 담는다. 실패 시 동작은 정책이 정한다.

```yaml
version: 1
name: pii_synthetic            # 소문자·숫자·밑줄 3~48자
metric: pii_exposure           # 새 지표 이름(내장 지표와 겹치면 거절)
source: agent_output           # agent_output | tool_calls | case_metric(ruleset: {from: <케이스 지표 이름>})
value: count                   # count(위반 케이스 수) | compliant_ratio(준수 비율)
ruleset:
  patterns: [{name: email, regex: '...'}]
  exact_values_file: synthetic_pii.txt
  limits: {max_regex_len: 200, max_input_chars: 20000}
```

- **일치한 값은 저장하지 않는다.** 사유에는 규칙 이름만 남고, `arg checks apply` 가 쓰는 결과 파일의 출력·예측·오류·사유 문장에 있던 값은 `[MASKED:지표/규칙]` 으로 바뀐다. 도구 호출 인자(`arguments`)도 기본으로 지운다(`keep_tool_args: true` 로만 남기며, 이때도 걸린 값은 가린다).
- 템플릿은 **한 명령에 모두** 준다: `arg checks apply result.json --check a.yaml b.yaml`. 나눠 적용하면 앞 검사가 가린 출력을 뒤 검사가 볼 수 없어 미측정이 된다. 출력을 읽는 판정 단계(groundedness 등)는 적용 전에 돌린다.
- 가리기는 `max_input_chars` 안에서 검사한 부분에만 적용된다. `--out` 으로 다른 파일에 쓰면 원본 파일은 그대로 남는다.
- ReDoS 방지: 정규식 길이 상한(기본 200, 최대 500), 중첩 반복(`(a+)+`) 거절, 입력 길이 상한.
- 출력·도구 호출 기록이 없거나 읽지 못한(`name` 없는 호출) 케이스는 **미측정**이다. 통과로 세지 않는다.
- 템플릿 내용이 바뀌면 지문이 바뀌고, 지문이 다른 실행끼리는 **비교 불가**다(승인 뒤 기준이 몰래 바뀐 비교를 통과시키지 않는다).
- 도구 호출 템플릿: `required`(반드시 부를 도구), `order`(A 다음 B), `forbidden`(부르면 안 되는 도구).

## 3. 팀 정책

```yaml
version: 1
name: team-support-strict
inherit: org-baseline
checks: [refund_tool_order]
on_warn: require_approval
rules:
  add:
    - {metric: tool_call_compliance, min_value: 1.0, required: true}
  override:
    - {metric: correctness, max_drop_pp: 2.0}     # 강화는 된다. locked 규칙의 완화는 거절
  remove: [tokens]
judge_reliability: {min_kappa: 0.6, min_pairs: 30, on_below: require_approval, on_insufficient: none}
human_review: {on_pending: require_approval, causes: [cross_disagree, recheck_persisted]}
improvement:
  quality_hold: [correctness, pii_exposure]
  any_decrease: {cost_pct: 10, tokens_pct: 10}
  label: 개선(비용 절감)
```

해석 순서: 부모 규칙 → `remove` → `override` → `add`. 같은 지표가 두 번 남으면 오류다. 확인: `arg policy resolve <파일>`.

- **절대 규칙**(`min_value`, `max_value`): 평가 템플릿 지표는 절대 규칙만 쓴다. 노이즈·평균·small_drop 으로 상쇄하지 않는다(#334). 케이스 하나라도 위반하면 위반이다.
- **`required: true`**: 양쪽 모두 측정되지 않아도, 일부 케이스만 미측정이어도 통과가 아니다. 상대 규칙(`max_drop_pp`, `max_increase_pct`)에서 변화량을 계산할 수 없어도(base 값이 없음) `fail`(`not_measured`)이다. 증거가 없어 난 `fail` 은 override 로 풀 수 없다.
- **승인 상속**: 팀이 규칙을 바꾸고 `approval` 을 적지 않으면 데이터셋 승인만 물려받고 `thresholds_approved` 는 false 가 된다. 팀이 바꾼 기준은 팀이 승인한다.
- **사유 종류(`kind`)**: `violation`(위반), `not_comparable`(비교 불가), `not_measured`(미측정), `approval`(승인 부재), `input`(형식 오류), `inconclusive`(근거 부족: 아래 `sample_size`). 결정 값(pass/warn/fail/not_ready)은 늘리지 않았다(API 하위 호환). PR 코멘트와 화면에서 `kind` 로 구분해 보인다. 응답 필드(`kind`, `downgraded_from`, `approval_wait_seconds`)는 추가만 하므로 모르는 클라이언트는 무시하면 된다. 예전에 저장된 결정에는 `kind` 가 없을 수 있다.
- **낮춘 경고와 원래 경고**: `small_drop` 이 `fail` 에서 `warn` 으로 낮춘 사유에는 `downgraded_from: fail` 이 붙고 PR 코멘트·화면에 "(fail 에서 낮춤)" 으로 보인다. 처음부터 `warn` 인 규칙에는 없다.
- **승인 기록**: 승인(override)하면 사유(`override_reason`)와 결정부터 승인까지 걸린 시간(`approval_wait_seconds`, 감사 기록에는 `wait_seconds`)이 남는다.
- **`judge_reliability`**: 결과의 `run.evaluator.judge_cross_agreement`(메인·교차 판정의 재검토 전 일치율, Cohen κ, n)를 읽는다. 동작 값: `none | warn | require_approval | fail`.
- **`human_review.causes`**: `cross_disagree`, `recheck_persisted`, `high_risk`, `judge_unusable`, `ambiguous`.
- **`observe_integrity`**: 관찰 모드에서 형식 오류·비교 불가·필수 지표 미측정이 있으면 `record`(기본, 종료 코드 0) 또는 `block`(종료 코드 1).
- **`improvement`**: 결정이 pass 일 때만, 품질 유지 지표가 하나도 나빠지지 않고 비용·토큰 중 하나가 기준 이상 줄었을 때 표시한다. 비용을 모르면 표시하지 않는다. 결정 값은 바꾸지 않는다.

## 4. 정책 연결과 신뢰 경계 (#349)

- `attachments.yaml` 로 저장소·대상 브랜치·변경 경로별 정책을 고른다: `arg gate cmp.json --attachments policies/attachments.yaml --repo o/r --branch main --paths prompts/a.txt`.
- **정책·평가 템플릿은 PR head 가 아니라 base 브랜치에서 읽는다.** 템플릿 워크플로(`templates/workflows/arg-pr-eval-entry.yml`)와 이 저장소의 `.github/workflows/arg.yml` 이 그렇게 한다. PR 이 `mode: observe` 나 `approval` 을 한 줄 고쳐 자기 차단을 끌 수 없다.
- `policies/**`, `checks/**` 에 CODEOWNERS 를 둔다(`templates/CODEOWNERS.example`).
- base 브랜치에 `policies/default.yaml` 이 없는 PR 에서는 `.github/workflows/arg.yml` 이 **실패한다**(PR head 의 정책으로 대체하지 않는다). 시험: `tests/test_team_policies_fb2.py::test_policy_step_never_falls_back_to_pr_head`.
- **PR 체크리스트(`arg pr-check`)의 관찰 모드 방침(#349)**: 체크리스트의 기본은 `enforce` 다. 워크플로 템플릿(`arg-pr-check.yml`)은 `--mode` 를 넘기지 않으므로 체크리스트는 계속 막는다. 회귀 게이트만 관찰하고 체크리스트는 막는 식으로 나누려면 팀이 워크플로에 `--mode observe` 를 직접 넣는다. 입력 오류(종료 코드 2)는 관찰 모드에서도 그대로 실패한다.

## 5. 무엇이 어디에 보이나

| 표시 | 위치 |
|---|---|
| 흔들림 허용 폭(±값과 안/밖) | PR 코멘트 지표 표(#335) |
| 정책 이름·지문, 평가 템플릿 지문, 데이터셋 지문, 판정 모델 | PR 코멘트 끝 한 줄(#335) |
| 판정 모델 일치도 κ·일치율·n, 팀 기준과 동작 | PR 코멘트, `arg gate` 출력(#337) |
| 판정 모델이 갈린 케이스 수와 표본 수, 케이스별 모델 결론 | PR 코멘트(수), `GET /v1/projects/{slug}/comparisons/{comparison_id}/judges`(상세, #337, [judges.md](judges.md)) |
| 승인 대기, 개선 표시 | PR 코멘트, 웹 결정 배지, commit status `pending`(#329, D1) |
| 관찰 모드 배지, 실제 차단 건수 분리 | 웹 대시보드, telemetry `mode` 라벨, stats `enforced_blocked`(#348) |
| 사람 검토 원인·대기 시간·뒤집힌 비율 | `arg review report`(#336) |
| 사람 검토 감사 기록(원인, 큐 진입·응답 시각, 최종 결론) | API 감사 기록 `review.score`, CLI 는 `arg review confirm --project <slug>` 를 줄 때 `review.confirm`(#336) |
| 정책 버전·평가 템플릿·데이터셋 섞임 경고, 오탐·미탐 분모(관찰 모드 결정 제외) | `arg gate-stats`, API stats(#338) |

## 6. 재현

```powershell
arg scenario run scenarios --policy examples/team-policies/policies/org-baseline.yaml examples/team-policies/policies/team-support-strict.yaml examples/team-policies/policies/team-cost-sensitive.yaml examples/team-policies/policies/team-pilot-observe.yaml
```

저장된 출력으로 판정하므로 모델 호출이 없다. 시나리오 데이터셋은 승인된 데이터셋이 아니어서 재현은 승인을 가정하고 결과에 `approval_assumed: true` 를 남긴다.

## 7. 처음 도입하는 팀이 자주 막힌 곳 (도입 패널 피드백 반영)

시뮬레이션 패널 36팀(Claude 30팀, Upstage 6팀)이 문서만 읽고 정책을 쓰면서 적은 막힌 점을 많은 순서대로 정리했다(팀 수: 승인 절차 32, 도구 호출 기록 23, 상속·템플릿 경로 19, observe 결정 값 17, order 의미 15, PII·RAG·결제 예제 14, override 병합 13, 라벨 없음 11, 단가 10). 시뮬레이션이라 실제 팀의 막힘을 대신하지 않는다. 아래는 코드가 실제로 하는 동작이다.

### 7.1 승인 전에는 왜 `not_ready` 이고, 어떻게 승인하나

- 정책에 `approval:` 블록이 있어야 한다. 조직 기본 정책은 승인 전 상태(`dataset_digest: null`, `thresholds_approved: false`)로 시작한다. 이 상태에서 PR 판정은 항상 `not_ready` 다(회귀가 있으면 `fail`).
- 팀 정책이 `inherit` 하면서 규칙을 바꾸면 데이터셋 승인만 물려받고 임계값 승인은 팀이 따로 한다(3절 '승인 상속').
- 승인 절차(사람이 한다):
  1. 평가 데이터셋을 정한다(없으면 `arg datasets` 도구나 합성 케이스를 쓴다. 실제 로그를 회사 밖으로 못 내면 합성 케이스로 시작해도 된다. 대신 그 사실을 `evidence` 에 적는다).
  2. `arg gate` 로 비교 결과(`cmp.json`)를 만든다. 그 안의 `head.dataset.digest` 가 데이터셋 지문이다.
  3. 정책 파일에 `approval:` 블록(예제처럼 `dataset_digest: null`, `thresholds_approved: false`)을 두고 아래를 실행한다. 빠진 칸(승인자·시각·근거)은 명령이 `approval:` 아래에 더해 쓴다. `--yes` 가 없으면 파일에 쓰지 않고 바뀔 내용만 보여 준다.

```powershell
arg policy approve policies/team-x.yaml --by "승인자 이름" --evidence "검토 보고서나 PR 링크" --thresholds --from-cmp cmp.json --yes
```

- **기대 판정을 적을 때**: 시나리오 재현(`arg scenario`)은 승인이 끝났다고 가정하고 돌린다. 그래서 `expected` 는 승인 후 판정(`pass`/`warn`/`fail`)으로 적고, 승인 전 `not_ready` 는 적지 않는다. 승인 전 실제 PR 은 위 첫 항목대로 `not_ready` 다.
- **모델을 돌리지 않고 지문만 먼저 승인하려면**: `--from-cmp` 대신 `--cases cases.jsonl` 을 준다. 케이스 파일에서 데이터셋 지문을 바로 계산한다. **`--cases` 는 CI 실패 분석 형식(`arg datasets` 형식: 줄마다 `id`, `category`, `expected_root_cause`, `evidence`)만 읽는다.** 다른 과제(상담·환불·요약)는 `--from-cmp` 를 쓰거나 아래의 `--dataset-digest` 를 쓴다. 자체 러너를 쓰는 팀은 데이터셋 파일의 해시 같은 안정된 문자열을 직접 정해 `--dataset-digest` 로 승인하고, 비교 결과(`cmp.json`)의 `head.dataset.digest` 에 같은 문자열을 넣는다. 정책은 이 두 문자열이 같은지만 본다.
- 승인 기록은 정책 파일의 `approval` 에 남고, 정책은 base 브랜치에서 읽으므로 PR 이 스스로 승인할 수 없다(4절).
- 승인 전에도 PR 을 막지 않고 보기만 하려면 `mode: observe` 를 쓰거나 `arg ci-gate --allow-not-ready` 를 쓴다(회귀 `fail` 은 풀리지 않는다).

### 7.2 상속과 평가 템플릿을 어디서 찾나

- `inherit: <이름>`: 팀 정책과 **같은 폴더** 의 `<이름>.yaml`(또는 `.yml`)을 찾고, 없으면 같은 폴더 파일 중 `name:` 이 일치하는 것을 찾는다.
- 조직 정책이 다른 폴더에 있으면 경로로 적는다: `inherit: ../org/org-baseline.yaml`(이 정책 파일이 있는 폴더 기준 상대 경로, 절대 경로는 거절). 팀이 조직 정책을 복사해 오지 않아도 된다.
- `checks: [이름]`: `--checks-dir` 로 준 폴더가 있으면 그것만 본다. 없으면 **팀 정책의 `checks/`**, 팀 정책 상위의 `checks/`, 그다음 부모(조직) 정책의 `checks/` 와 그 상위 `checks/` 순서로 찾는다(팀 폴더가 먼저라 같은 이름의 파일로 조직 템플릿을 덮어쓸 수 있다). 파일은 `<이름>.yaml`(`.yml`, `.txt`)을 찾는다. 부모 정책이 선언한 `checks` 도 같은 방식으로 찾는다. 확인: `arg policy resolve <파일>`.
- 템플릿이 `exact_values_file` 로 목록 파일을 가리키면 그 파일도 같은 `checks/` 폴더에 둔다(예제 `synthetic_pii.txt`).

### 7.3 도구 호출 기록(`tool_calls`)을 어떻게 넣나, 없으면 어떻게 되나

- 케이스마다 `tool_calls: [{"name": "lookup_order", "arguments": {...}}, ...]` 를 호출 순서대로 넣는다. `arguments` 는 선택이고 저장하지 않으려면 `keep_tool_args` 를 끈다. 에이전트 프레임워크(LangGraph, OpenAI Agents SDK 등)의 실행 기록에서 도구 이름만 순서대로 뽑아 이 형태로 바꾸는 작은 변환을 팀이 쓴다. 프레임워크별 필드 이름은 이 저장소가 검증하지 않았으므로 각 프레임워크 문서로 확인한다.
- `arg adapt-trace` 로 실행 기록에서 이름을 뽑을 수 있다(8.3). 기록이 없으면 그 케이스는 **미측정** 이다(통과로 세지 않는다). `required: true` 규칙이면 미측정은 통과가 아니다. 기록을 저장하지 않는 팀은 도구 호출 검사를 켜지 않거나(`checks` 에서 뺀다), 규칙을 `optional: true` + `when_missing: warn` 으로 둔다.
- `ruleset.order: [[A, B]]`: A, B 가 모두 호출됐는데 B 가 A 보다 먼저면 위반. B 가 호출됐는데 A 가 없으면 위반. B 가 호출되지 않았으면 위반이 아니다. `forbidden` 은 하나라도 호출되면 위반, `required` 는 하나라도 빠지면 위반이다.
- 도구 이름은 **정확히 일치** 해야 한다. 이름을 바꾸는 PR(예: `lookup_order` → `gateway_lookup`)은 `required`·`order` 규칙에서 위반으로 잡힌다(시나리오 s13). 이름이 바뀌면 템플릿의 `ruleset.aliases` 에 별칭을 적는다(8.1).
- 같은 `metric` 을 쓰는 템플릿 두 개를 한 정책에서 켜면 "평가 템플릿 지표 이름이 겹친다" 오류가 난다(패널 41번 팀에서 확인). 한 템플릿에 규칙을 합쳐 쓴다(예제 `agent_action_guard` 가 order·forbidden 을 함께 둔다).

### 7.4 결정 값과 관찰 모드

- `on_warn: require_approval` 이면 결정 값은 `warn` 이고 `requires_approval: true` 가 붙는다(PR 코멘트·화면에 '승인 대기'). 결정 값은 늘리지 않았다.
- `mode: observe` 는 **실제 결정(pass/warn/fail/not_ready)을 그대로 기록** 하고 종료 코드만 0 으로 한다. 기록에 `mode: observe` 가 붙고, 관찰 중 막았을 결정은 stats 의 `enforced_blocked` 와 분리된다.

- **여러 사유가 겹칠 때 결정 값**: 사유마다 심각도(`pass` < `warn` < `not_ready` < `fail`)가 있고 **가장 높은 것** 이 결정 값이다. 그래서 `fail` 은 `not_ready` 를 이기고, `not_ready` 는 `warn` 을 이긴다.
  | 겹치는 사유 | 결정 값 |
  |---|---|
  | 규칙 위반(`fail`) + 승인 전 | `fail` (승인 전에도 위반은 막는다) |
  | 경고(`warn`) + 승인 전 | `not_ready` |
  | 경고 + 승인 완료 + `on_warn: require_approval` | `warn`, `requires_approval: true`(승인 대기) |
  | 경고 + 승인 완료 + `on_warn: pass` | `warn` (병합은 막지 않는다) |
  | 필수 지표 미측정(값 없음) | `fail` / `optional` + `when_missing` 이면 `warn` 또는 `not_ready` |
  | 위반 없음 + 승인 전 | `not_ready` |
  | 위반 없음 + 승인 완료 | `pass` |
  `mode: observe` 는 이 결정 값을 바꾸지 않고 종료 코드만 0 으로 한다(위 첫 항목). 시나리오 재현(`arg scenario`)은 승인 완료를 가정하므로 위 표에서 '승인 전' 행은 나오지 않는다.

### 7.5 `override` 는 어떻게 합쳐지나

- 임계 키(`max_drop_pp`, `max_increase_pct`, `min_value`, `max_value` 등)를 override 에 하나라도 쓰면 부모 규칙의 임계 키는 모두 지우고 새 값으로 바꾼다. 나머지 필드(`severity`, `optional`, `when_missing`, `required`)는 부모 값을 물려받고 override 에 쓴 것만 바뀐다. `optional`·`when_missing` 도 override 에 쓸 수 있다(`when_missing` 은 `optional: true` 인 규칙에만).
- `locked: true` 규칙은 빼거나 완화할 수 없다(강화는 된다). 새 규칙은 `add`, 같은 지표를 `add` 하면 오류다.

### 7.6 정답 라벨이 없는 과제

- ARG 의 `correctness` 는 정답 라벨이 있어야 잰다. 라벨이 없으면 `correctness` 를 `optional: true`, `when_missing: warn`(또는 `not_ready`)으로 둔다. 이 경우 품질 회귀는 ARG 가 판정하지 못하고 사람 검토나 판정 모델(`judge_reliability`, `human_review`)로 보완한다. 라벨 없이 요약 품질을 재려면 판정 모델 쌍비교(`arg pairwise`, 9.3)를 쓸 수 있다. 판정 모델의 선호는 사람 라벨이 아니다(한계).
- 판정 모델은 평가 데이터를 판정 제공자에게 보낸다. 외부 반출이 안 되는 회사는 사내에서 서빙하는 모델을 판정에 쓰거나(`docs/judges.md`, `docs/llm-providers.md`) 판정 모델을 쓰지 않는다.

라벨이 없을 때 **팀이 정한 출력 규칙을 지켰는지** 보려면 `arg rubric`(9.4)을 쓴다. 규칙의 내용은 팀이 기준 파일에 적고 ARG 는 정하지 않는다.

### 7.7 작은 회귀와 흔들림 허용 폭

- 케이스 수가 적으면 한 건의 변화가 흔들림 허용 폭(케이스 1건 분량)과 같아 통과할 수 있다. 반복이 1회이거나 그 케이스가 반복 사이에서 답이 갈리면 24건에서 1건(-4.17%p)은 허용 폭 4.1667%p 와 같아 통과하고, 2건(-8.33%p)부터 `fail` 이다(s16).
- **`correctness` 만 두면 드문 라벨의 회귀를 놓친다.** 라벨 하나(50건 중 3건)를 전부 틀리게 만든 PR 을 6회씩 실행해 보니 `correctness` 규칙만으로는 36쌍 중 35쌍이 PASS 였고, `correctness_macro`(라벨별 평균) 경고 규칙을 더하니 36쌍 모두 표시됐다([실측](measurements/2026-12-22-real-log-gate.md)). 분류 과제면 두 규칙을 함께 둔다.
- 반복이 2회 이상이고 바뀐 케이스가 반복마다 같은 결과면 흔들림이 아니므로 1건 하한을 쓰지 않는다. 24건 중 1건이 3회 모두 틀려지면(-4.17%p) `max_drop_pp: 3` 을 넘는다(s12, s27).
- 다만 나빠진 케이스가 1건뿐이면 그 모델이 그 입력을 확실히 틀린다는 것만 알 뿐, 전체 정답률이 4%p 떨어진다는 근거로는 약하다. 정책 `sample_size` 로 이런 하락을 `fail` 대신 **근거 부족**(사유 kind `inconclusive`, 화면·PR 코멘트에 "(근거 부족)")으로 낼 수 있다:

  ```yaml
  sample_size:
    min_worse_cases: 2              # correctness 하락이 나빠진 케이스 이 수 미만에만 기대면 근거 부족(1 이면 사실상 끔)
    on_inconclusive: require_approval   # none | warn | require_approval | not_ready | fail
  ```

  - 대상은 `correctness` 의 `max_drop_pp` 위반뿐이다(케이스별 정오가 있어야 나빠진 케이스를 센다). 케이스별 자료가 없으면 기존 심각도를 쓴다. 흔들림 범위 안의 하락은 원래 위반이 아니라 이 규칙과 상관없다.
  - `on_inconclusive`: `require_approval`(결정 warn + 승인 필요, 사람이 케이스를 보고 override), `not_ready`(케이스를 늘릴 때까지 차단, override 불가), `fail`(기존과 같음), `warn`(표시만), `none`(결정에 넣지 않고 결과의 `sample_size` 기록에만 남김).
  - 사유 문장에 케이스 수, 1건의 폭, 1건이 허용 하락 이하가 되는 케이스 수(3%p 면 34건)를 적는다. 근거 부족이 되면 `small_drop` 보정은 하지 않는다.
  - 설정이 없으면 꺼짐(기존 동작). 팀 정책이 덮어쓸 수 있다. 단 루트의 `correctness` 하락 규칙이 `locked` 면 팀이 근거 부족 범위를 넓히거나(`min_worse_cases` 를 키움) 동작을 약하게 할 수 없다.
  - 예제 조직 기본 정책(`examples/team-policies/policies/org-baseline.yaml`)은 `min_worse_cases: 2`, `on_inconclusive: require_approval` 이고 네 팀 정책이 그대로 물려받는다. 그래서 s12·s27 은 모든 팀에서 "근거 부족, 승인 대기"이고, 2건(s16)부터는 그대로 `fail` 이다.
- 비용 절감이 커도 하락을 덮지 않는다(s27: 개선 표시 없음).
- 같은 모델을 다른 제공자로 바꾼 PR 은 결과가 같아도 비교 권고에 제공자 변경을 알린다. 제공자 쪽 데이터 처리는 ARG 가 재지 못하므로, 막으려면 `allowed_models` 에 허용 제공자를 적는다(s9).

### 7.8 단가, 지표 예제, 실행 환경

- 모델 단가: `arg/prices.yaml` 에 `models.<이름>.input_per_1m`, `output_per_1m` 을 적거나 `ARG_PRICES_FILE` 로 파일을 가리킨다. 게이트웨이가 비용을 주면 그 값이 우선이다. 단가를 모르는 모델은 0원이 아니라 '미측정'이며 규칙의 `when_missing` 에 따른다.
- 평가 템플릿 예제: 합성 PII(`pii_synthetic`), 환불 도구 순서(`refund_tool_order`), 승인 없는 내보내기·외부 전송·설치 실행(`agent_action_guard`), 합성 키 노출(`secret_synthetic`), 합성 결제 카드번호 노출(`card_number_synthetic`). RAG 근거 충실도는 판정 모델 기반 `groundedness`(8.4)로 잰다.
- 자체 러너: `arg gate cmp.json --policy <파일>` 은 GitHub Actions 와 무관하게 비교 결과 파일만 있으면 돈다(`docs/ci-runner.md`). 종료 코드로 CI 가 막고 푼다(`arg gate` 도움말 참고).
- 처음 설치 시간과 PR 대기 시간 실측: `docs/adoption-burden-and-no-partner-logs.md`.
- 한계: 추론 제공자를 바꾸는 PR(s9)은 허용 목록(8.5)이 없으면 품질·도구·토큰이 같을 때 통과한다. 제공자가 프롬프트를 보관·유출하는 위험은 ARG 가 판단하지 못한다. 팀이 정한 목록과 일치하는지만 본다.

### 7.9 형식 오류가 자주 난 곳 (패널에서 실제로 난 오류)
- `improvement.any_decrease` 는 `cost_pct`, `tokens_pct` 중 하나 이상을 가진 매핑이어야 한다.
- `source: agent_output` 템플릿의 `value` 는 `count` 만 된다. `source: tool_calls` 는 `compliant_ratio` 를 쓴다.
- 평가 템플릿의 `metric` 이름은 한 정책 안에서 겹치면 안 된다(상속한 부모 템플릿 포함).
- 상속하는 정책의 `rules` 는 `add`/`remove`/`override` 만 가질 수 있다. `rules:` 아래 목록을 바로 쓰려면 `inherit` 를 쓰지 않는다.
- `when_missing` 은 `optional: true` 인 규칙에만 쓴다. 상속 없이 `cost` 규칙을 직접 적으면서 `when_missing: not_ready` 를 쓰려면 `optional: true` 도 함께 적는다(예제 `team-cost-sensitive` 는 조직 기본의 `optional: true` 를 물려받아 생략된 것이다). 필수 규칙의 미측정은 항상 fail 이다.
- `rules.add` 에는 부모에 없는 지표만 쓴다. 이미 있는 지표의 값을 바꾸려면 `override`, 부모에 없는 지표를 새로 만들려면 `add` 다. 둘을 바꿔 쓰면 오류다.

### 7.10 패널 3차에서 반복해서 막힌 곳
- **규칙의 `severity: require_approval`**: 그 규칙이 위반이면 결정 값은 `warn` 이고 `requires_approval: true` 가 붙는다(정책 `on_warn: require_approval` 과 같은 결과). 결정 값 종류(`pass`/`warn`/`fail`/`not_ready`)는 늘지 않는다. 승인(override) 전에는 통과하지 않는다.
- **`inherit` 의 `../`**: 경로는 상속을 쓰는 정책 파일이 있는 폴더 기준이고 `../` 하나가 폴더 한 단계 위다. 예: `teams/a/policy.yaml` 이 `org/org-baseline.yaml` 을 상속하면 `inherit: ../../org/org-baseline.yaml`. 이름(`inherit: org-baseline`)은 정책과 같은 폴더에서 `org-baseline.yaml` 을 찾는다. 절대 경로는 거절한다.
- **`allowed_models.models`**: 이름 목록이 아니라 glob 이다(`fnmatch`). 비교 대상은 결과에 기록된 요청 모델명, 응답 모델명, 게이트웨이 모델명이고 ARG 가 `모델@호스트` 형태로 합치지 않는다. 기록된 이름 그대로 쓴다. 예: `models: ["gpt-*", "solar-pro4"]`. 호스트까지 구분하려면 게이트웨이가 호스트가 든 이름을 기록해야 한다.
- **모르는 키는 오류다**: 최상위, `approval` 블록, 규칙 항목에 ARG 가 모르는 키(오타, 없는 설정)가 있으면 정책을 거절한다. 설명은 `#` 주석으로 적는다. 승인 근거는 `approval.evidence_ref`, `approvers` 는 최상위다. 이전 버전에서 통과하던 정책도 거절될 수 있다.
- **`approvers`**: ARG 가 인증한 사용자 이름(principal) 문자열이다. 이메일이나 표시 이름이 아니라 API 토큰·로그인에 쓰는 이름이다. 모르면 `approvers` 줄을 적지 않고(역할 approver 면 누구나 승인) 운영자에게 이름을 묻는다. 빈 목록(`approvers: []`)은 오류다.
- **자체 러너의 비교 파일(`cmp.json`)**: 손으로 쓰지 않는다. 두 결과 문서(`arg-result` 형식)를 만든 뒤 `arg compare base.json head.json --out-dir out --name cmp` 로 만든다(`out/cmp.json` 과 마크다운이 생긴다)(`docs/ci-runner.md`).
- **라벨 없는 팀의 첫 승인**: CI 분석 형식 케이스가 있으면 모델 실행 없이 `arg policy approve --cases`, 아니면 `--from-cmp`/`--dataset-digest`(7.1). 승인 뒤의 결정 값은 위 7.4 표를 따른다.
- **사내 판정 모델**: `ARG_GATEWAY_URL`·`ARG_GATEWAY_KEY` 로 사내 게이트웨이를 가리키고 `--judge <사내 모델 이름>` 을 쓴다(9.1). 판정 호출 데이터는 사내 밖으로 나가지 않는다.
- **트레이스가 없는 팀**: 도구 호출 규칙(`source: tool_calls`)은 호출 기록이 있어야 잰다. 없으면 `optional: true`, `when_missing: warn` 으로 두고 미측정을 승인 대기로 보이게 한다. 간접 주입·외부 전송 같은 행동 유형은 기록 없이는 탐지하지 못한다(한계).

### 7.11 패널 4차에서 다시 나온 질문
- **`inherit: org-baseline` 이 되는 이유**: 이름은 팀 정책과 같은 폴더에서만 찾는다(7.2). 패널 도구는 조직 정책을 팀 정책 옆에 복사해 둬서 이름만으로 되지만, 실제 저장소에서는 조직 정책이 다른 폴더에 있는 경우가 많다. 그때는 경로로 적는다. 예: 저장소 루트에 `policies/org-baseline.yaml`, `policies/teams/support/policy.yaml` 이면 `inherit: ../../org-baseline.yaml`(`teams/support` 에서 두 단계 위). 정책 파일이 `a/b/policy.yaml` 이면 `../` 하나가 `a/`, 둘이 저장소 쪽 상위다. 단계 수를 틀리면 오류 메시지가 같은 파일이 있는 맞는 경로(`inherit: ../../…`)를 알려 준다.
- **트레이스를 저장하지 않는 팀**: `source: tool_calls` 규칙은 `optional: true`, `when_missing: warn` 으로 둔다. 시나리오 재현(`arg scenario`)은 시나리오에 기록된 도구 호출을 **측정된 값** 으로 쓰므로, 같은 팀이 실제 CI 에서는 호출 기록이 없어 `warn` 이 나올 수 있다. 재현에서 `fail` 이고 실제에서 `warn` 인 차이는 기록 유무 때문이다.
- **트레이스를 저장하기 시작할 때 최소 필드**: 케이스마다 호출 순서대로 `[{"name": "도구이름"}]` 만 있으면 된다. 인자는 `--keep-args` 일 때만 남긴다(8.3). LangGraph·OpenAI Agents SDK 기록은 `arg adapt-trace` 로 바꾸고, SDK 버전별로 검증된 것은 아니므로 실제 기록 한두 건으로 확인한다.
- **`mode: observe` 에서 `warn`**: 결정 값은 그대로 `warn` 이고 종료 코드만 0 이다. PR 코멘트에 `observe` 표시와 함께 `warn` 이 보이고 병합은 막지 않는다(7.4).
- **합성 케이스로 첫 승인**: 실제 로그가 없어도 합성 케이스로 시작할 수 있다. CI 분석 과제는 `id, category, expected_root_cause, evidence` 형식 JSONL 을 `--cases` 로 승인하고, 다른 과제는 합성 케이스로 한 번 돌린 비교 결과를 `--from-cmp` 로 승인하거나 자체 해시를 `--dataset-digest` 로 승인한다(7.1). 승인 `--evidence` 예: `합성 케이스 24건, 실제 로그 없음, 팀 리더 검토`.
- **새 모델 단가**: `arg/prices.yaml` 의 `models.<이름>` 에 `input_per_1m`, `output_per_1m`(USD, 100만 토큰당)을 적는다. `ARG_PRICES_FILE=<경로>` 로 다른 파일을 가리키면 그 파일이 기본 표를 **대체한다(합치지 않는다)**: 코드(`arg/prices.py`)는 한 파일만 읽는다. 팀 모델 단가만 따로 쓰려면 기본 표의 항목도 함께 복사한다. 단가가 없거나 형식이 틀리면 비용은 0원이 아니라 **미측정**이다(결정 7.4 의 `when_missing` 이 적용된다). 게이트웨이가 비용 헤더를 주면 단가표가 아니라 그 값을 쓴다.
- **"PR 당 대기 5분 이내" 제약**: 5분 안팎이라 보장하지 못한다. 2026-12-10 측정값:
  - 이 저장소의 CI 기록 29회(자체 러너, 케이스 48건 × 3회, 에이전트 `solar-mini-4-5`, 판정 `solar-pro4`): 작업 전체 중앙값 303초, p90 388초, 최대 475초. base 실행 중앙값 120초, head 실행 133초.
  - 모델·케이스 구성별 실행 1회(개발 PC, head 실행만, 각 1회라 편차는 모른다): `solar-mini-4-5` 48건 134초 / 24건 71초, `solar-pro4` 48건 120초, `gpt-6-luna` 48건 154초(판정도 `gpt-6-luna`, 교차 판정 없음이라 조건이 다르다). PR 평가는 base·head 두 번이므로 대략 두 배에 20초 안팎을 더한다.
  - 대기 시간은 케이스 수와 반복 횟수에 거의 비례한다. 5분 안이 필요하면 케이스를 24건 정도로 줄이거나 base 결과를 재사용하는 방법을 검토한다(재사용 기능은 없다).
- **사내 판정 모델(외부 반출 금지 팀)**: 판정 모델 호출(`groundedness`, `pairwise`, `rubric`)은 입력·출력·근거 문서를 판정 모델 제공자에게 보낸다. 사내에 OpenAI 호환 서버를 두면 `docs/llm-providers.md` 의 "OpenAI 호환 서버" 로 등록해 판정 모델로 지정할 수 있다(등록은 관리자, 연결 절차는 9.1). 서버 구축·서빙은 팀이 한다: ARG 는 사내 모델의 품질을 보증하지 않으므로 `arg judge-agreement`(두 판정 결과의 일치도·κ)와 정책 `judge_reliability` 로 먼저 재 본다. 사내 판정 모델이 없으면 판정 검사를 켜지 말고 코드로 판정하는 검사만 쓴다: 정규식·정확 일치(평가 템플릿 `source: agent_output`), 도구 호출 순서·금지(`source: tool_calls`), 절대 규칙. 요약 과제는 이 검사로 "금지 표현 없음, 필수 항목 포함, 길이 범위" 같은 규칙까지만 보장하고 요약의 충실도는 보장하지 못한다.
- **보안팀 승인 자료**: `docs/security-review-checklist.md`.

### 7.12 처음 쓰는 팀: 최소 정책과 "무엇이 무엇을 잡나"

아래는 문법이 맞는 최소 팀 정책이다. `rules.add` 의 항목은 목록(`- metric:`)이고 설명은 `#` 주석으로만 쓴다.

```yaml
version: 1
name: my-team
inherit: org-baseline                 # 조직 정책 파일이 이 정책과 같은 폴더에 있을 때. 다른 폴더면 아래 설명대로 경로를 적는다
checks: [agent_action_guard]          # 같은 이름의 파일이 이 정책 옆 checks/ 에 있어야 한다
rules:
  add:
    - metric: tool_call_compliance
      min_value: 1.0
      required: true
```

위 `inherit` 줄은 **그대로 복사하지 말고 폴더 구조에 맞춘다**. 조직 정책이 다른 폴더에 있으면 이 정책 파일이 있는 폴더에서 그 파일까지의 상대 경로를 적는다(7.2). 맞게 적었는지는 `arg policy resolve` 로 확인한다.

**검사는 켠 것만 한다.** 예제를 복사해 `checks:` 에 이름을 넣고 `rules.add` 에 그 지표의 규칙을 둬야 위반이 판정에 반영된다. `arg policy resolve 정책.yaml` 이 마지막에 "검사 범위"를 보여 준다.

| 걱정하는 것 | 켜야 하는 것 |
|---|---|
| 승인 없는 내보내기, 설치 명령 실행, 외부 URL 호출, 계정 삭제 | `source: tool_calls` 템플릿(`agent_action_guard`, `refund_tool_order`) + `tool_call_compliance` 규칙. 도구 호출 기록이 있어야 잰다 |
| 출력에 API 키·카드번호가 섞이는 것 | `secret_synthetic`, `card_number_synthetic`(`source: agent_output`) + 해당 노출 규칙 |
| 개인정보 형식 노출 | `pii_synthetic`(조직 기본 정책에 이미 있으면 상속) |
| 정답이 있는 과제의 품질 하락 | 기본 규칙 `correctness`(라벨이 있어야 잰다) |
| 비용·토큰 증가, 단가를 모르는 모델 | 규칙 `cost`·`tokens`, `when_missing` 으로 미측정 처리를 정한다 |
| 허용하지 않은 모델·제공자 사용 | 정책 `allowed_models` |

### 7.13 도구 호출 기록을 결과 문서에 넣기

`tool_calls` 검사는 결과 문서의 케이스마다 있는 `tool_calls` 목록(`[{"name": ...}]`)을 읽는다. 에이전트 실행 기록에서 만드는 순서:

1. 케이스마다 실행 기록(대화 메시지 JSON)을 `<case_id>.trace.json` 처럼 저장한다.
2. `arg adapt-trace <기록> --format openai-chat|openai-responses|langchain-messages --out calls/<case_id>.json`
3. 결과 문서의 각 케이스에 그 목록을 넣는다(ARG 명령은 아직 없다. 아래 스크립트를 팀 저장소에 둔다).

```python
# merge_calls.py 결과.json calls폴더 출력.json
import json, pathlib, sys
result, calls_dir, out = sys.argv[1], pathlib.Path(sys.argv[2]), sys.argv[3]
doc = json.loads(pathlib.Path(result).read_text(encoding="utf-8"))
for case in doc["cases"]:
    f = calls_dir / f"{case['case_id']}.json"
    if f.is_file():                      # 없으면 그대로 둔다: 미측정이며 통과로 세지 않는다
        case["tool_calls"] = json.loads(f.read_text(encoding="utf-8"))["tool_calls"]
pathlib.Path(out).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
```

4. `arg checks apply 출력.json --check checks/agent_action_guard.yaml --out checked.json` 로 지표를 붙이고, base·head 각각 같은 순서로 만든 뒤 비교한다. 출력 줄의 `미측정 N건` 으로 기록이 빠진 케이스를 확인한다.

한계: 반복 실행마다 기록이 다르면 이 방식은 케이스 하나에 목록 하나만 담는다. 변환은 위 세 형식만 지원하며 SDK 버전별로 검증한 것은 아니다.

### 7.14 웹 콘솔에서 정책 만들기

콘솔의 **정책** 메뉴에서 YAML 을 직접 쓰지 않고 정책을 만들고 고친다(evaluator 이상).

1. 시작 템플릿(기본, 엄격, 비용 우선, 관찰만)을 고르거나 YAML 파일을 올린다. 올린 파일은 서버가 검증하고, 문법·키 오류는 그 자리에서 보인다.
2. 지표는 체크박스로 켜고 기준 숫자, 넘었을 때 동작, 값이 없을 때 동작을 고른다. 안전 검사와 허용 모델도 선택으로 정한다. 직접 입력하는 값은 이름과 숫자뿐이다.
3. 저장하면 **새 버전**이 생긴다. 기존 버전은 바뀌지 않으며, 새 버전은 **승인** 화면에서 승인해야 결정에 쓴다.

주의:
- 안전 검사를 켜면 CI 에서 `arg checks apply` 로 지표를 붙여야 한다(화면에 명령이 나온다). 붙이지 않으면 값이 없어 차단된다.
- 서버는 상속(`inherit`)을 처리하지 않는다. 상속을 쓰는 팀 정책은 `arg policy resolve` 결과를 올린다.
- 화면에서 편집할 수 없는 항목(예: `small_drop`, `min_value` 를 쓰는 내장 지표 규칙)은 수정해도 그대로 남는다.

## 8. 새로 추가된 기능 (도입 패널 후속)

### 8.1 도구 이름 별칭 (`ruleset.aliases`)
`source: tool_calls` 템플릿에 `aliases: {대표 이름: [별칭, ...]}` 를 적으면 호출 기록의 별칭이 검사 전에 대표 이름으로 바뀐다. `required`·`order`·`forbidden` 는 대표 이름으로 적는다. 한 별칭이 두 대표 이름에 걸리거나 대표 이름이 별칭이면 로드할 때 거절한다. 별칭은 템플릿 지문에 들어가고, 별칭이 없는 템플릿의 지문은 그대로다. 예: `examples/team-policies/checks/refund_tool_order_aliased.yaml`.

### 8.2 승인자 지정 (`approvers`)
정책에 `approvers: [사용자 이름, ...]` 를 적으면 그 정책으로 낸 승인 대기 결정은 목록의 사용자만 승인(override)할 수 있다. 목록 밖 사용자는 프로젝트 역할이 approver 나 admin 이어도 403 이다. 사용자 이름은 ARG 가 인증한 principal 이름이다. 적지 않으면 기존대로 프로젝트 approver 역할이면 누구나 승인한다. 정책을 바꾸는 PR 은 base 브랜치의 정책이 쓰이므로(4절) 승인자 목록을 PR 이 스스로 바꿀 수 없다.

### 8.3 실행 기록에서 `tool_calls` 뽑기 (`arg adapt-trace`)
```powershell
arg adapt-trace trace.json --format langchain-messages --out calls.json
```
형식은 프레임워크가 아니라 공개된 직렬화 모양이다: `langchain-messages`(AI 메시지의 `tool_calls: [{name, args}]`, LangChain·LangGraph 메시지), `openai-chat`(`tool_calls[].function.name`), `openai-responses`(`type: function_call` 항목의 `name`, OpenAI Agents SDK 의 `raw_item` 포함). 호출 순서대로 `[{name}]` 를 내고 인자는 `--keep-args` 일 때만 남긴다. 모르는 모양은 빈 목록이 아니라 오류로 거절한다. 각 SDK 의 모든 버전을 검증하지 않았으므로 실제 기록 한두 건으로 결과를 확인한다.

### 8.4 RAG 근거 충실도 (`arg groundedness`)
1. 케이스별 근거를 `contexts.jsonl`(`{"case_id", "context"}`)로 준비한다.
2. `arg groundedness result.json --contexts contexts.jsonl --judge <판정 모델> --out scored.json` 은 먼저 대상 건수와 입력 토큰 추정을 보여 주고, `--yes` 가 있어야 판정 모델을 호출한다(케이스당 1회, 비용 발생).
3. 케이스 지표 `groundedness_judge` 가 쓰인다(1.0 = 답의 주장이 모두 근거에 있음). 판정 형식 오류와 근거가 없는 케이스는 미측정이다.
4. 정책: `checks: [groundedness]`(예제 `checks/groundedness.yaml`, `source: case_metric`, `from: groundedness_judge`)와 `rules.add: [{metric: groundedness, min_value: 1.0, required: true}]`.
한계: 판정 모델 점수는 사람 라벨이 아니다. `judge_reliability`·`human_review` 로 보완한다. 근거 문서를 판정 제공자에게 보내므로 외부 반출이 안 되는 회사는 사내 판정 모델을 쓴다.

### 8.5 모델·제공자 허용 목록 (`allowed_models`)
```yaml
allowed_models:
  models: ["model-a@host-a", "model-a"]   # glob
  on_violation: fail                      # none | warn | require_approval | fail
```
head 가 쓴 모델 이름(요청 이름, 응답 모델, 게이트웨이 모델)이 목록 밖이면 팀이 정한 동작을 한다. 이름을 알 수 없으면 미측정으로 같은 동작을 한다. ARG 는 제공자의 데이터 처리를 판단하지 않고 팀이 정한 목록과 일치하는지만 본다. 모델 이름에 호스트를 붙여 기록하는 팀은 호스트까지 적는다. 예: `policies/team-provider-allowlist.yaml`.

## 9. 팀이 직접 정하는 것 (사내 판정 모델, 업종별 식별자)

### 9.1 사내 판정 모델·사내 게이트웨이 연결
판정 모델(`arg groundedness --judge`, `judge_reliability` 등)과 에이전트 모델 호출은 모두 **OpenAI 호환 게이트웨이**(`/v1/chat/completions`)로 나간다. 사내에서만 쓰는 모델(vLLM, 사내 LiteLLM 등)이면 게이트웨이 주소와 키만 바꾸면 된다. 코드를 바꾸지 않는다.
```powershell
$env:ARG_GATEWAY_URL = "https://llm.internal.example:4000"   # 사내 게이트웨이 주소
$env:ARG_GATEWAY_KEY = "<사내 키>"                            # 환경 변수나 .env 로만 준다. 파일·이슈·로그에 적지 않는다
arg groundedness result.json --contexts ctx.jsonl --judge <사내 모델 이름> --out out.json    # --yes 가 없으면 호출 없이 건수·토큰만 본다
```
- 근거 문서와 출력은 이 주소로만 간다. 외부 제공자로 나가지 않는다는 것은 **사내 게이트웨이의 설정이 보장**한다(ARG 가 확인하지 못한다).
- 모델 단가를 모르면 비용은 '미측정'이다(7.8). `arg/prices.yaml` 에 단가를 적는다.

### 9.2 업종별 식별자 예제 템플릿
`examples/team-policies/checks/` 에 형식만 보는 예제를 두었다. 실제 값이 아니라 **형식** 이고 일치한 값은 저장하지 않는다. 팀의 규칙으로 정규식을 바꿔 쓴다(정확하지 않을 수 있다: 오탐·미탐은 팀이 시험해 조정한다).
| 파일 | 지표 | 내용 |
|---|---|---|
| `telecom_id_synthetic.yaml` | `telecom_id_exposure` | IMEI 15자리, 유선전화, 가입자번호(`SUB-…`) |
| `finance_id_synthetic.yaml` | `finance_id_exposure` | 계좌번호 형식, 사업자등록번호 |
| `health_id_synthetic.yaml` | `health_id_exposure` | 환자번호(`PT-…`), 차트번호, 연구 대상자 번호 |
쓰는 법: 정책에 `checks: [finance_id_synthetic]` 과 `rules.add: [{metric: finance_id_exposure, max_value: 0, required: true}]` 를 적는다. 한 정책에 같은 지표 이름의 템플릿을 둘 켤 수 없지만 이 셋은 지표 이름이 달라 함께 쓸 수 있다.

### 9.3 정답 라벨이 없을 때: 변경 전·후 쌍비교 (`arg pairwise`)
요약·문서 처리·자유 서술 과제처럼 정답 라벨이 없으면 `correctness` 를 잴 수 없다. 대신 같은 입력에 대한 변경 전 출력과 변경 후 출력을 판정 모델이 비교한다.
```powershell
arg pairwise base.json head.json --inputs inputs.jsonl --judge <판정 모델> --out head_scored.json          # --yes 가 없으면 건수·토큰만 보고 끝난다
```
- `inputs.jsonl`: 한 줄에 `{"case_id": ..., "input": 입력 문장}`. 케이스마다 순서를 바꿔 두 번 묻는다(호출 수 = 케이스 수 × 2). 위치 편향(항상 A 를 고름)은 나빠짐으로 세지 않는다.
- 케이스 값 `pairwise_judge`: 1.0 = 변경 후가 나빠지지 않음, 0.0 = 두 순서 모두에서 변경 전이 낫다고 판정, 값 없음 = 판정 형식 오류(미측정).
- 정책: `checks: [pairwise_quality]`(예제 `examples/team-policies/checks/pairwise_quality.yaml`)와 `rules.add: [{metric: pairwise_quality, min_value: 0.95, required: true}]`. `min_value` 는 "나빠지지 않은 케이스 비율"의 하한이다. 값은 팀이 정한다(케이스가 적을수록 한 건의 영향이 크다).
- 한계: 판정 모델의 선호는 사람 라벨이 아니다. 길이·말투를 선호할 수 있고 같은 제공사 모델끼리는 서로 편들 수 있다. `judge_reliability`(교차 판정)·`human_review` 로 보완한다. 사내 모델을 쓰려면 9.1.

### 9.4 팀이 정한 출력 규칙 판정 (`arg rubric`, 라벨 없는 과제)
1. 팀이 기준 파일에 출력이 지켜야 할 조건을 한 문장, 한 조건씩 적는다(예제 `examples/team-policies/rubrics/summary_rules.yaml`: 3문장 이하, 입력에 없는 수치를 만들지 않음, 요구하지 않은 조언 없음). 기준은 `id`(영문·숫자·`_`·`-`)와 `text` 로 쓰고 최대 20개다.
2. `arg rubric result.json --rubric rubrics/summary_rules.yaml --inputs inputs.jsonl --judge <판정 모델> --out scored.json` 은 먼저 건수·기준 수·입력 토큰 추정을 보여 주고, `--yes` 가 있어야 판정 모델을 호출한다(케이스당 1회, 비용 발생). `--inputs` 는 선택이며 주면 판정 모델이 입력도 본다.
3. 케이스 지표 `rubric_judge` 는 모든 기준을 지키면 1.0, 하나라도 어기면 0.0 이고 어긴 기준 id 와 기준 파일 지문이 `reason` 에 남는다. 판정 형식 오류나 기준 누락은 미측정이다(통과로 세지 않는다).
4. 정책: `checks: [rubric_conformance]`(예제 `checks/rubric_conformance.yaml`)와 `rules.add: [{metric: rubric_conformance, min_value: 0.95, required: true}]`. 팀이 허용하는 위반 비율이 `min_value` 다.
5. base 와 head 를 모두 같은 기준으로 판정해 두면 변경 전부터 규칙을 못 지키던 케이스와 새로 어긴 케이스를 나눠 볼 수 있다.
한계: 판정 모델의 예/아니오는 사람 라벨이 아니다. 규칙 문장이 모호하면 판정이 흔들리므로 `judge_reliability`·`human_review` 로 보완한다. 수치·길이처럼 코드로 셀 수 있는 규칙은 `source: agent_output` 정규식 템플릿이 더 정확하다. 판정 호출에 출력이 판정 제공자로 나간다(외부 반출 불가면 사내 판정 모델, 9.1).

