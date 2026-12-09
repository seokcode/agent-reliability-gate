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
source: agent_output           # agent_output | tool_calls
value: count                   # count(위반 케이스 수) | compliant_ratio(준수 비율)
ruleset:
  patterns: [{name: email, regex: '...'}]
  exact_values_file: synthetic_pii.txt
  limits: {max_regex_len: 200, max_input_chars: 20000}
```

- **일치한 값은 저장하지 않는다.** 사유에는 규칙 이름만 남는다. 도구 호출 인자(`arguments`)도 기본으로 지운다(`keep_tool_args: true` 로만 남김).
- ReDoS 방지: 정규식 길이 상한(기본 200, 최대 500), 중첩 반복(`(a+)+`) 거절, 입력 길이 상한.
- 출력·도구 호출 기록이 없는 케이스는 **미측정**이다. 통과로 세지 않는다.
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
- **`required: true`**: 양쪽 모두 측정되지 않아도, 일부 케이스만 미측정이어도 통과가 아니다.
- **승인 상속**: 팀이 규칙을 바꾸고 `approval` 을 적지 않으면 데이터셋 승인만 물려받고 `thresholds_approved` 는 false 가 된다. 팀이 바꾼 기준은 팀이 승인한다.
- **사유 종류(`kind`)**: `violation`(위반), `not_comparable`(비교 불가), `not_measured`(미측정), `approval`(승인 부재), `input`(형식 오류). 결정 값(pass/warn/fail/not_ready)은 늘리지 않았다(API 하위 호환). PR 코멘트와 화면에서 `kind` 로 구분해 보인다.
- **`judge_reliability`**: 결과의 `run.evaluator.judge_cross_agreement`(메인·교차 판정의 재검토 전 일치율, Cohen κ, n)를 읽는다. 동작 값: `none | warn | require_approval | fail`.
- **`human_review.causes`**: `cross_disagree`, `recheck_persisted`, `high_risk`, `judge_unusable`, `ambiguous`.
- **`observe_integrity`**: 관찰 모드에서 형식 오류·비교 불가·필수 지표 미측정이 있으면 `record`(기본, 종료 코드 0) 또는 `block`(종료 코드 1).
- **`improvement`**: 결정이 pass 일 때만, 품질 유지 지표가 하나도 나빠지지 않고 비용·토큰 중 하나가 기준 이상 줄었을 때 표시한다. 비용을 모르면 표시하지 않는다. 결정 값은 바꾸지 않는다.

## 4. 정책 연결과 신뢰 경계 (#349)

- `attachments.yaml` 로 저장소·대상 브랜치·변경 경로별 정책을 고른다: `arg gate cmp.json --attachments policies/attachments.yaml --repo o/r --branch main --paths prompts/a.txt`.
- **정책·평가 템플릿은 PR head 가 아니라 base 브랜치에서 읽는다.** 템플릿 워크플로(`templates/workflows/arg-pr-eval-entry.yml`)와 이 저장소의 `.github/workflows/arg.yml` 이 그렇게 한다. PR 이 `mode: observe` 나 `approval` 을 한 줄 고쳐 자기 차단을 끌 수 없다.
- `policies/**`, `checks/**` 에 CODEOWNERS 를 둔다(`templates/CODEOWNERS.example`).
- PR 체크리스트(`arg pr-check`)는 회귀 게이트와 따로 `--mode observe` 로 정한다(첫 적용에서 회귀 게이트만 풀고 체크리스트는 막는 일이 없게 팀이 고른다).

## 5. 무엇이 어디에 보이나

| 표시 | 위치 |
|---|---|
| 흔들림 허용 폭(±값과 안/밖) | PR 코멘트 지표 표(#335) |
| 정책 이름·지문, 평가 템플릿 지문, 데이터셋 지문, 판정 모델 | PR 코멘트 끝 한 줄(#335) |
| 판정 모델 일치도 κ·일치율·n, 팀 기준과 동작 | PR 코멘트, `arg gate` 출력(#337) |
| 승인 대기, 개선 표시 | PR 코멘트, 웹 결정 배지, commit status `pending`(#329, D1) |
| 관찰 모드 배지, 실제 차단 건수 분리 | 웹 대시보드, telemetry `mode` 라벨, stats `enforced_blocked`(#348) |
| 사람 검토 원인·대기 시간·뒤집힌 비율 | `arg review report`(#336) |
| 정책 버전 섞임 경고, 오탐·미탐 분모 | `arg gate-stats`, API stats(#338) |

## 6. 재현

```powershell
arg scenario run scenarios --policy examples/team-policies/policies/org-baseline.yaml examples/team-policies/policies/team-support-strict.yaml examples/team-policies/policies/team-cost-sensitive.yaml examples/team-policies/policies/team-pilot-observe.yaml
```

저장된 출력으로 판정하므로 모델 호출이 없다. 시나리오 데이터셋은 승인된 데이터셋이 아니어서 재현은 승인을 가정하고 결과에 `approval_assumed: true` 를 남긴다.
