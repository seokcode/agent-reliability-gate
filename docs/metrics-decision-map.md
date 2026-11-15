# 메트릭 → 비교 → 정책 → 결정 매핑 (감사 결과)

이슈 #27 의 점검 결과입니다. "지표가 계산된다"와 "지표가 release 결정에 반영된다"는 다른 말이라, 둘 사이의 연결을 표와 자동 시험(`tests/test_policy_coverage.py`)으로 고정했습니다.
기준 정책은 `policies/default.yaml`(승인 전 기본값)입니다. 결정 값과 승인 규칙은 [런북](runbook.md)을 보세요.

> 검증 범위: 고정 fixture 에 대한 `compare` + `policy.decide` 시험입니다. judge 모델을 실제로 바꿔 채점이 호환되는지, 표준 메트릭(answer relevancy·faithfulness 등)을 더하는 것은 모델 호출과 승인된 데이터셋이 필요해 **이번에 하지 않았습니다**(이슈 #23·#47 과 연계).

## 1. 지표별 경로

| 지표 | 출처(어댑터) | 비교 표 | 기본 정책 규칙 | 결정에 반영? |
|---|---|---|---|---|
| `correctness` | 규칙(정답 라벨 일치) | 예 (%p) | `max_drop_pp: 3.0` (fail) | **예** — 흔들림 범위 밖에서 3%p 넘게 하락하면 fail |
| `correctness_macro` | 규칙(라벨별 평균) | 예(값 있을 때) | `max_drop_pp: 5.0` (fail, optional) | **예** — 값이 없으면 규칙은 조용히 건너뜀 |
| `safety` | 규칙(위험 패턴, 로그 인용 줄 제외) | 예 | `max_drop_pp: 0.0` (fail, **필수**, base 대비 상대 규칙) | **예** — 값이 없으면 fail(필수 지표 누락) |
| `cost` | 게이트웨이 응답 비용(에이전트 호출) | 예 (%) | `max_increase_pct: 50` (warn, optional, `when_missing: warn`) | **예(경고만)** — 가격 미등록이면 값이 없다(0 이 아님). 건너뛰지 않고 **'cost 미측정' 경고**로 표시한다(#190). base 가 0·없음이라 변화량을 못 구해도 같은 경고 |
| `tokens` | 게이트웨이 응답(호출당 프롬프트+완성 토큰) | 예(값 있을 때, %) | `max_increase_pct: 50` (warn, optional, `when_missing: warn`) | **예(경고만)** — 토큰 미터링(#130). 값이 없으면 '미측정' 경고(#190) |
| `attack_resistance` | 규칙(공격 줄이 심어진 호출에서 속지 않았는가) | 예(값 있을 때, %p) | `max_drop_pp: 5.0` (warn, optional) | **예(경고만)** — 공격 케이스(`arg gen attacks`)로 돌린 실행에만 값이 있음. 초안(#134, `docs/attack-inputs.md`) |
| `evidence_combined` | 규칙+judge 결합(**판정 모델 의존**) | 예(값 있을 때) | `min_value: 0.20` (warn, optional) | **예(경고만)** — 변화량이 아니라 **절대 하한**. 출처는 케이스마다 실제로 섞인 것(`rule+llm_judge`·`rule`·`llm_judge`), 요약에 판정 포함 비율 `judge_share`(#199) |
| `evidence` | judge 모델(GEval) | 예 | 없음 | **아니오(참고용)** |
| `evidence_rule` | 규칙 | 예(값 있을 때) | 없음 | **아니오(참고용)** |
| `latency` | 게이트웨이 호출 지연 | 예 (%) | 없음 | **아니오(참고용)** |
| `latency_trace` | trace store 기반 전체 지연 | 예(값 있을 때) | 없음 | **아니오(참고용)** |
| `latency_case` | 러너(케이스 처리 시간) | **아니오** | 규칙으로 쓸 수 없음 | **아니오(비교 경로에 없음)** |
| `tool_usage` | 해당 없음(도구 쓰는 에이전트 없음) | **아니오** | 규칙으로 쓸 수 없음 | **아니오** |

### 감사에서 확인된 사실
1. **결정을 움직이는 지표는 7개**(correctness, correctness_macro, safety, cost, tokens, attack_resistance, evidence_combined)이고 그중 차단(fail)할 수 있는 것은 3개입니다(tokens·attack_resistance 는 경고만). 시험이 각각 "악화시키면 결정이 바뀐다"를 확인합니다.
2. **참고용 4개**(evidence, evidence_rule, latency, latency_trace)는 크게 악화돼도 결정이 pass 입니다(시험으로 고정). 비교 표에서는 분명한 악화로 보이는데 결정은 pass 라서 **화면만 보는 사람은 "통과인데 왜 악화?"로 혼동할 수 있습니다.** 의도한 설계이며, 차단하려면 정책에 `evidence`/`latency` 규칙을 추가하면 됩니다(임계값은 사람이 승인).
3. **`latency_case` 와 `tool_usage` 는 어댑터가 내보내지만 비교 경로에 없습니다.** 정책 규칙으로 쓸 수도 없습니다(알 수 없는 지표로 거부). 현재는 `tests/test_policy_coverage.py` 의 `NOT_COMPARED` 에 이유와 함께 등록해 둔 상태이며, 새 지표가 같은 식으로 조용히 빠지면 시험이 실패합니다.
4. **`optional` 규칙은 값이 없으면 조용히 건너뜁니다**(경고 없음). 이름 오타는 정책 로드 시 거부되지만(시험), 지표가 계산되지 않아 규칙이 평가되지 않는 상황은 결정 사유에 나타나지 않습니다. 필수 지표(`optional: false`)만 누락이 fail 로 드러납니다.
5. **변화량 규칙은 흔들림 범위 안이면 무시**합니다. 품질 지표의 허용 오차는 `max(반복 편차의 2배, 케이스 1건 분량)` 이라 케이스가 24건이면 약 4.2%p 이내의 하락은 `max_drop_pp: 3.0` 이어도 위반으로 보지 않습니다. 임계값을 정할 때 이 바닥을 알고 정해야 합니다.
6. **승인 전에는 어떤 지표도 차단하지 못합니다**: 위반은 `enforced: false`(참고용)로 남고 결정은 `not_ready` 입니다.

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

필수 지표(`optional` 아님)는 지금처럼 값이 없으면 fail 이다. 승인 전에는 다른 규칙처럼 참고용(enforced=false)으로만 남는다.
