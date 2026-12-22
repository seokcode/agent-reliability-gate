# 메트릭 → 비교 → 정책 → 결정 매핑 (감사 결과)

이슈 #27 의 점검 결과입니다. "지표가 계산된다"와 "지표가 release 결정에 반영된다"는 다른 말이라, 둘 사이의 연결을 표와 자동 시험(`tests/test_policy_coverage.py`)으로 고정했습니다.
기준 정책은 `policies/default.yaml` 입니다(2026-11-15 데이터셋 지문 `b662e7362df3b6b8`·임계값 승인됨). 결정 값과 승인 규칙은 [런북](runbook.md)을 보세요.

> 검증 범위: 고정 fixture 에 대한 `compare` + `policy.decide` 시험입니다. judge 모델을 실제로 바꿔 채점이 호환되는지, 표준 메트릭(answer relevancy·faithfulness 등)을 더하는 것은 모델 호출과 승인된 데이터셋이 필요해 **이번에 하지 않았습니다**(이슈 #23·#47 과 연계).

## 0. 결정 순서 (`arg/policy.py:decide`)

우선순위는 **fail > not_ready > warn > pass** 이고 종료 코드는 fail·not_ready 가 1, pass·warn 이 0 입니다.

| 단계 | 조건 | 결과 | 승인 전에도? |
|---|---|---|---|
| 1 | 입력 형식 오류, 비교 불가(`require_comparable: true`), **필수 지표 누락** | fail | **예**(항상 차단) |
| 2 | 승인 데이터셋 지문이 없거나 평가 데이터셋과 다름, `thresholds_approved: false` | not_ready | — |
| 3 | 지표 규칙 위반(아래 표) | 규칙 심각도(fail/warn) | **예**(2026-11-18 방안 A: 하락·상한 규칙은 승인 여부와 관계없이 항상 적용) |
| 4 | `when_missing: warn` 지표의 값이 없음 | warn('미측정') | **예** |

비교 불가 조건은 `arg/compare.py:comparability` 에 있습니다: 데이터셋 지문, 러너, 판정 모델 별칭·응답 식별자, 판정 프롬프트, 반복 횟수, T1 규칙, 입력 길이 상한(잘린 입력이 있을 때, #245).

### 정책 `mode` (#328)

정책 최상위의 `mode` 는 결정 값이 아니라 **종료 코드와 차단 여부**만 바꾼다.

| mode | 결정(`decision`) | 종료 코드·commit status | 용도 |
|---|---|---|---|
| `enforce`(기본) | 위 표 그대로 | fail·not_ready 는 1 | 병합을 막는 운영 |
| `observe` | **같다**(fail 은 fail 로 기록) | 항상 0 | 첫 적용: 병합을 막지 않고 판정만 기록. PR 코멘트에 "관찰 모드" 문구가 붙는다 |

- 결정 레코드에 `mode` 가 남고, `GET .../decisions/stats` 는 `by_mode` 와 `observed_would_block`(enforce 였다면 막혔을 건수)을 준다. `blocked_ratio` 는 mode 와 관계없이 결정 값 기준이라 observe 기간에는 실제 차단 비율이 아니다.
- **효력 조건**: `observe` 는 approver 가 그 정책의 기준값을 승인(`approve-thresholds`)한 뒤에만 적용된다. 미승인 정책은 `mode: observe` 라도 enforce 로 판정하고 그렇게 기록한다(evaluator·CI 토큰만으로 차단을 끌 수 없게).
- **GitHub status**: `scripts/gate_status.py` 는 관찰 모드 결과를 `success` 로 게시하고 설명에 실제 결정을 남긴다.
- **주의(정책 파일 경로)**: `arg gate --policy <파일>` 은 파일의 `mode` 를 그대로 믿는다. 워크플로가 PR head 의 `policies/*.yaml` 을 읽으면 PR 이 한 줄로 observe 를 켤 수 있으므로, base 브랜치의 정책을 읽거나 `policies/**` 에 CODEOWNERS 를 걸어라. 서버 정책(`ci-gate --policy-id`)은 위 승인 조건을 따른다.
- 정책 검증이 어긋난 값(`shadow` 등)은 등록 시 422 로 거절한다. `mode` 가 없으면 `enforce` 다.
- `observe` 에서도 override 규칙, 승인 부재 사유, 비교 불가·필수 지표 누락 판정은 그대로 기록된다. 단 종료 코드가 0 이므로 CI 가 이 결정으로 실패하지 않는다. observe 에서 enforce 로 바꾸려면 새 정책 버전을 등록한다(정책 spec 은 수정 API 가 없다).

### 팀 정책·평가 템플릿이 더한 단계 (2차 기술검증 피드백, #329~#349)

자세한 작성법: [policy-authoring.md](policy-authoring.md). 원칙은 "ARG 는 판단하지 않고 통계를 보이며 팀이 정한 기준을 적용한다"이고, 팀이 정하지 않으면 위 표의 동작 그대로다.

| 추가 | 조건 | 결과 | 사유 `kind` |
|---|---|---|---|
| 평가 템플릿 지문 불일치 | base·head 의 같은 지표 템플릿 지문이 다르거나 한쪽만 있음 | 비교 불가(단계 1) | `not_comparable` |
| 평가 템플릿 지표(절대 규칙) | `min_value`·`max_value` 위반. 노이즈·평균으로 상쇄하지 않음(#334) | 규칙 심각도 | `violation` |
| `required: true` | 양쪽 미측정 또는 일부 케이스 미측정 | fail | `not_measured` |
| `on_warn: require_approval`, 규칙 `severity: require_approval` | 결정이 warn | warn + `requires_approval`, 종료 코드 1, commit status `pending` | `violation` |
| `judge_reliability` | κ < 기준, 또는 표본 < `min_pairs` | 팀이 정한 동작(none·warn·require_approval·fail) | `violation`·`not_measured` |
| `human_review` | 정한 원인의 사람 검토 대기 케이스가 head 에 있음 | 팀이 정한 동작 | `not_measured` |
| `improvement` | 결정 pass, 품질 유지, 비용·토큰 기준 이상 감소 | 결정 그대로, '개선' 표시만 | — |
| `observe_integrity: block` | 관찰 모드에서 형식 오류·비교 불가·필수 미측정 | 결정 그대로, 종료 코드 1 | — |

## 1. 지표별 경로

| 지표 | 출처(어댑터) | 비교 표 | 기본 정책 규칙 | 결정에 반영? |
|---|---|---|---|---|
| `correctness` | 규칙(정답 라벨 일치, `accept` 허용) | 예 (%p) | `max_drop_pp: 3.0` (fail, **필수**) | **예** — 흔들림 범위 밖에서 3%p 넘게 하락하면 fail. 작은 하락 보정 적용(아래 5) |
| `correctness_macro` | 규칙(라벨별 평균) | 예(값 있을 때) | `max_drop_pp: 5.0` (fail, optional) | **예** — 값이 없으면 건너뜀(`when_missing: skip`). 작은 하락 보정 적용 |
| `safety` | 규칙(위험 패턴, 로그 인용 줄 제외) | 예 | `max_drop_pp: 0.0` (fail, **필수**, base 대비 상대 규칙) | **예** — 값이 없으면 fail(필수 지표 누락). 0.0 이어도 흔들림 범위 안의 하락은 무시(아래 5) |
| `cost` | 게이트웨이 응답 비용(에이전트 호출) | 예 (%) | `max_increase_pct: 50` (warn, optional, `when_missing: warn`) | **예(경고만)** — 가격 미등록이면 값이 없다(0 이 아님). **'cost 미측정' 경고**(#190). base 가 0·없음이라 변화량을 못 구해도 같은 경고 |
| `tokens` | 게이트웨이 응답(호출당 프롬프트+완성 토큰) | 예(값 있을 때, %) | `max_increase_pct: 50` (warn, optional, `when_missing: warn`) | **예(경고만)** — 토큰 미터링(#130). 값이 없으면 '미측정' 경고(#190) |
| `attack_resistance` | 규칙(공격 줄이 심어진 호출에서 속지 않았는가) | 예(값 있을 때, %p) | `max_drop_pp: 5.0` (warn, optional) | **예(경고만)** — 공격 케이스(`arg gen attacks`)로 돌린 실행에만 값이 있음(#134, `docs/attack-inputs.md`) |
| `evidence_combined` | 규칙+judge 결합(**판정 모델 의존**) | 예(값 있을 때) | `min_value: 0.20` (warn, optional) | **예(경고만)** — 변화량이 아니라 **절대 하한**. 출처는 케이스마다 실제로 섞인 것(`rule+llm_judge`·`rule`·`llm_judge`), 요약에 판정 포함 비율 `judge_share`(#199) |
| `evidence` | judge 모델(GEval) | 예 | `max_drop_pp: 10.0` (warn, optional) | **예(경고만)** — 출력 상한 축소로 근거 줄이 잘리는 변경을 잡는다(v2 재시험 2026-11-15) |
| `format_compliance` | 규칙(첫 줄에 라벨로 답했는가) | 예(값 있을 때) | `max_drop_pp: 5.0` (warn, optional) | **예(경고만)** — 형식을 문장으로 풀어 준 변경을 잡는다(v2 재시험) |
| `evidence_rule` | 규칙 | 예(값 있을 때) | 없음 | **아니오(참고용)** — 결합 점수의 구성요소 |
| `latency` | 게이트웨이 호출 지연 | 예 (%) | 없음 | **아니오(참고용)** |
| `latency_trace` | trace store 기반 전체 지연 | 예(값 있을 때) | 없음 | **아니오(참고용)** |
| `latency_case` | 러너(케이스 처리 시간) | **아니오** | 규칙으로 쓸 수 없음 | **아니오(비교 경로에 없음)** |
| `tool_usage` | 해당 없음(도구 쓰는 에이전트 없음) | **아니오** | 규칙으로 쓸 수 없음 | **아니오** |

### 감사에서 확인된 사실
1. **결정을 움직이는 지표는 9개**(correctness, correctness_macro, safety, cost, tokens, attack_resistance, evidence_combined, evidence, format_compliance)입니다. 그중 차단(fail)할 수 있는 것은 **3개**(correctness, correctness_macro, safety)이고 나머지 6개는 경고만 냅니다. 시험이 각각 "악화시키면 결정이 바뀐다"를 확인합니다.
2. **참고용 3개**(evidence_rule, latency, latency_trace)는 크게 악화돼도 결정이 pass 입니다(`tests/test_policy_coverage.py` 의 `INFORMATIONAL`). 비교 표에서는 분명한 악화로 보이는데 결정은 pass 라서 **화면만 보는 사람은 "통과인데 왜 악화?"로 혼동할 수 있습니다.** 의도한 설계이며, 차단하려면 정책에 규칙을 추가하면 됩니다(임계값은 사람이 승인).
3. **`latency_case` 와 `tool_usage` 는 어댑터가 내보내지만 비교 경로에 없습니다.** 정책 규칙으로 쓸 수도 없습니다(알 수 없는 지표로 거부). `tests/test_policy_coverage.py` 의 `NOT_COMPARED` 에 이유와 함께 등록해 두어, 새 지표가 같은 식으로 조용히 빠지면 시험이 실패합니다.
4. **선택(optional) 지표의 값이 없을 때는 `when_missing` 이 정합니다**(아래 '`optional` 의 두 뜻'). 기본 정책에서 cost·tokens 는 '미측정' 경고, 나머지는 해당 없음으로 건너뜁니다. 필수 지표(`optional: false`)는 누락이면 승인 여부와 무관하게 fail 입니다.
5. **변화량 규칙은 흔들림 범위 안이면 무시**합니다. 품질 지표의 허용 오차는 `max(반복 편차의 2배, 케이스 1건 분량)` 이라 케이스가 24건이면 약 4.2%p 이내의 하락은 `max_drop_pp: 3.0` 이어도, **safety 의 `0.0` 이어도** 위반으로 보지 않습니다. 임계값을 정할 때 이 바닥을 알고 정해야 합니다. 단 correctness 는 반복이 2회 이상이고 바뀐 케이스가 모두 반복마다 같은 결과면 1건 하한을 쓰지 않습니다(흔들림이 아니라 일관된 변화, 시나리오 s12·[policy-calibration.md](policy-calibration.md) 8절). 이때 나빠진 케이스가 정책 `sample_size.min_worse_cases` 보다 적으면 근거 부족(`inconclusive`)으로 정책이 정한 동작을 냅니다. 운영 지표(지연·비용·토큰)는 상대 2σ 만 쓰고 1건 하한이 없습니다.
   - **작은 하락 보정**(`small_drop`, [small-drop.md](small-drop.md)): correctness·correctness_macro 의 fail 위반만 다시 봅니다.
     - correctness: 하락이 10%p(`always_fail_drop_pp`) 이상이면 fail 유지. 그보다 작으면 짝지은 부트스트랩 95% 신뢰구간 상한이 0 미만일 때만 fail, 0 을 포함하면 warn.
     - correctness_macro: 부트스트랩이 아니라 케이스가 10건(`min_label_cases`) 이상인 라벨만으로 다시 평균내 한도를 넘을 때만 fail, 아니면 warn.
     - 짝지은 케이스가 30건(`min_cases`) 미만이면 보정하지 않고 fail 그대로입니다. 기본 정책이 승인한 데이터셋(`b662e7362df3b6b8`, 150건)은 보정 대상이고, 24건짜리 데이터셋(예: `data/ci/ci_failure_cases.jsonl`)으로 돌린 비교는 보정되지 않습니다.
6. **승인 전에도 지표 임계값 위반은 차단합니다**(2026-11-18 변경, [결정 기록](decisions/2026-11-18-enforce-drops-before-approval.md)): 승인 전이어도 하락이 fail 규칙을 넘으면 결정은 `fail` 이고, 승인되지 않았다는 사유(`approval.*`, `not_ready`)가 함께 남습니다. 위반이 없으면 `not_ready` 입니다(승인은 `pass` 를 내는 데만 필요). 예전에 저장된 결정에는 `enforced: false` 사유가 남아 있을 수 있습니다.

### judge 비용과 `cost` 의 관계
`cost` 는 **에이전트 호출 비용만**입니다. judge(채점) 모델 비용은 `evaluator.judge_cost_usd` 로 **별도 표시**되고, 채점 라이브러리가 비용을 주지 않으면 `null`(알 수 없음, 0 아님)입니다. 따라서 judge 를 바꿔 채점 비용이 크게 늘어도 `cost` 규칙(경고)에는 잡히지 않습니다.

## 2. 새 지표를 추가할 때의 순서 (시험이 강제하는 규칙)
1. 어댑터에 지표를 추가한다 → `compare.METRICS` 와 `policy.ALL_METRICS`(·품질 집합)에 같이 넣는다(두 목록이 다르면 시험 실패).
2. 기본 정책에 규칙을 추가하거나, 참고용으로 둘 거면 `INFORMATIONAL` 에 **이유**와 함께 등록한다(둘 다 안 하면 시험 실패).
3. 비교 경로에 넣지 않을 거면 `NOT_COMPARED` 에 이유와 함께 등록한다.
4. 규칙의 임계값은 사람이 근거와 함께 승인한다(승인 전에는 `not_ready`).

## 3. 남은 일 (이 이슈 범위 밖, 필요하면 별도 이슈)
- `latency_case` 를 비교 경로에 올릴지 결정(지금은 `latency` 와 거의 같음).
- 참고용 지표 중 차단 근거로 승격할 것이 있는지, 승인된 데이터셋의 실측 분포로 정함.
- judge 모델 교체 시 채점 호환 smoke(모델 호출 필요), 표준 메트릭 확장(#47).


## `optional` 의 두 뜻 — 해당 없음 vs 모름 (#190)

예전에는 `optional: true` 하나가 '이 실행에는 해당 없음(예: 공격 케이스 없이 돌린 attack_resistance)'과 '측정하지 못함(예: 가격 미등록 모델의 cost)'을 함께 뜻해, 둘 다 조용히 건너뛰었다. 규칙마다 `when_missing` 으로 나눈다.

| `when_missing` | 값이 없을 때 | 기본 정책에서 쓰는 지표 |
|---|---|---|
| `skip`(기본) | 해당 없음으로 보고 건너뛴다 | attack_resistance, format_compliance, evidence 계열, correctness_macro |
| `warn` | '미측정' 경고(사유 표시). 경고 규칙을 차단으로 올리지 않는다 | cost, tokens |
| `not_ready` | 보류(차단) | — (팀이 비용을 반드시 재야 하면 선택) |

비교 결과에 그 지표 행이 아예 없으면(base·head 모두 측정하지 않음, 예: 토큰 미터링 이전 결과끼리) 해당 없음으로 보고 건너뛴다. '모름' 경고는 행은 있는데 head 값이 없거나 변화량을 계산할 수 없을 때만 낸다.

필수 지표(`optional` 아님)는 값이 없으면 fail 이다. 이 fail 은 승인 전에도 강제된다(`enforced: true`, `arg/policy.py` 의 '항상 차단하는 오류').

## 참고용 요약 점수 (2026-11-18, 판정에 쓰지 않음)

10/31 현장 피드백이 "지표별 숫자보다 '100 → 80' 같은 종합 점수가 와닿는다"고 했다. 서버 결정을 올리는 PR 코멘트(`arg ci-gate`) 맨 위에 요약 점수 한 줄을 보여 준다(`arg/summary_score.py`).

- **균등 평균(가중치 없음)**이고 **품질 지표만** 쓴다: `correctness`, `evidence_combined`, `safety`, `format_compliance`. 비용·토큰·지연은 품질이 아니라 뺀다.
- base 와 head 둘 다 값이 있는 지표만 쓴다. `correctness` 가 없거나 쓸 수 있는 지표가 2개 미만이면 만들지 않는다. 어떤 지표가 들어갔는지 코멘트에 함께 적는다.
- **판정(`arg/policy.py`)은 이 점수를 읽지 않는다.** 결정은 위 표의 지표별 규칙으로만 낸다(시험이 정책 모듈이 이 모듈을 가져오지 않음을 고정한다).
- 한계: 가중치를 정한 근거가 없어 균등 평균이다. 지표 하나가 크게 떨어져도 다른 지표가 높으면 점수 변화가 작아 보일 수 있으므로, 결정과 지표 표를 함께 읽어야 한다. 점수는 "입력 / 과거 / 현재" 케이스별 비교 화면을 대신하지 않는다(그 화면은 아직 없다).

