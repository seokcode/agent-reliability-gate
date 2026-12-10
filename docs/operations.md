# 도입 단계와 차단 이후 절차

ARG 를 처음 붙이는 팀이 PR 을 한꺼번에 막지 않고 단계적으로 차단까지 가는 방법(#196)과, 차단된 뒤 수정·재평가·예외 승인으로 이어지는 운영 절차(#195)를 적는다.
결정 값의 의미는 [runbook.md](runbook.md), 지표별 규칙은 [metrics-decision-map.md](metrics-decision-map.md)를 본다.

## 1. 도입 단계 (#196)

`not_ready` 기본값은 바꾸지 않는다. 대신 **무엇을 필수 검사(required check)로 거는지**를 단계마다 늘린다.

| 단계 | 하는 일 | 게이트 실행 | 사용자에게 보이는 결정과 사유 | 다음 행동 |
|---|---|---|---|---|
| 0. 보고만 | 결과를 PR 코멘트로만 본다 | `arg gate … --allow-not-ready` (종료 코드 0) | `not_ready`(위반이 없을 때) 또는 `fail`(승인 전이어도 하락이 규칙을 넘으면, 2026-11-18부터 — 종료 코드 1) — "승인된 데이터셋이 없다(approval.dataset_digest 비어 있음)", "threshold 가 승인되지 않았다" | 평가 데이터셋을 고르고 사람이 라벨을 검토한다 |
| 1. 데이터셋 승인 | approver 가 데이터셋 지문을 승인한다(웹 '승인' 탭 또는 `POST /v1/projects/{slug}/datasets/{id}/approve`, 근거 필수) | 그대로 보고만 | `not_ready` — 임계값 미승인 사유만 남는다. 지표 위반은 **승인 전에도 적용된다**(2026-11-18 방안 A): 큰 하락이 있으면 결정이 `fail` 이고, 위반이 없을 때만 `not_ready` 다 | 같은 설정으로 2회 이상 돌려 흔들림을 보고 임계값을 정한다([policy-calibration.md](policy-calibration.md)) |
| 2. 임계값 승인 | approver 가 정책 임계값을 승인한다(`POST …/policies/{id}/approve-thresholds`, 파일 정책이면 `arg policy approve policies/default.yaml --thresholds --by <이름> --evidence <근거 링크> --yes`) | 그대로 보고만, 한동안 결과를 지켜본다 | `pass`/`warn`/`fail` 이 실제 값으로 나온다 | 오탐이 많으면 임계값을 다시 보정·승인한다 |
| 3. 차단 | 저장소 설정에서 `arg/gate` 상태를 required check 로 건다. `--allow-not-ready` 를 뺀 `arg gate` 를 쓴다 | 종료 코드 1(fail·not_ready)이면 머지 불가 | 위와 같음 | 차단되면 2절 절차 |

주의:
- 0~2 단계에서도 **비교 불가와 필수 지표 누락은 fail** 이다(승인과 무관). 예: 판정 모델이 다른 두 실행을 비교했거나 `safety` 가 없는 결과.
- 0~2 단계에서도 **하락·상한 규칙을 넘으면 fail** 이다(2026-11-18부터, [결정 기록](decisions/2026-11-18-enforce-drops-before-approval.md)). `--allow-not-ready` 는 `not_ready` 만 풀어 주므로 0단계(보고만)에서도 큰 하락이 있으면 종료 코드가 1 일 수 있다. 승인 전 `fail` 은 override 로 풀 수 없고 승인(또는 임계값 조정)으로 푼다.
- 평가 데이터셋 내용을 바꾸면 지문이 바뀌어 다시 `not_ready` 가 된다. 승인은 지문 단위다.
- `.github/workflows/arg.yml` 은 **고정 fixture 두 개를 비교**하는 0단계 예시라 PR 의 변경을 평가하지 않는다.
- **PR 의 실제 변경 평가**(#193): `.github/workflows/arg-pr-eval.yml`. 프롬프트·라벨·`arg/**`·정책을 바꾼 PR 에서 PR 의 base 커밋과 head 커밋을 **각각 체크아웃해** `arg run` 으로 실제 모델을 호출하고, 두 결과를 ARG 서버(`pr-gate` 프로젝트)에 외부 실행으로 올려 **서버에서** 비교·결정한다(승인 상태·감사 기록·예외 승인이 서버에 있다). commit status `arg/pr-eval` 과 PR 코멘트 하나를 남기고 fail/not_ready 면 job 이 실패한다.
  - 데이터셋: `data/ci/pr_gate_cases.jsonl` 48건(서버 `pr-gate` 의 `pr_gate_cases` v1, 지문 `db6d919f01d5c16e`, 2026-11-16 승인). base·head 모두 head 쪽 파일을 읽고 서버가 승인 지문과 대조한다. 24건일 때는 케이스 1건이 4.2%p 라 흔들림만으로 fail 이 났다(#300). 48건이라 정책의 `small_drop`(30건 이상)도 적용된다.
  - 필요한 설정: secret `ARG_GATEWAY_KEY`(모델 게이트웨이 키, `arg run` 만 씀), `ARG_PR_GATE_TOKEN`(게이트 프로젝트 evaluator 의 ARG API 키, 90일), variable `ARG_API_URL`·`ARG_PR_GATE_PROJECT`·`ARG_PR_GATE_DATASET_ID`·`ARG_PR_GATE_POLICY_ID`.
  - fork PR 은 secret 이 없어 건너뛴다(`pull_request_target` 은 쓰지 않는다). 비용: PR 1회 = base·head 각 72 에이전트 호출 + 판정 약 144 호출 + 교차 판정. 실측 대기시간·토큰·비용과 추정식은 `docs/pr-eval-cost.md`(#194): PR 1회 p50 약 226초, 약 $0.045(추정).
  - 3단계(차단)로 가려면 저장소 설정에서 `arg/pr-eval` 을 required check 로 건다. 경로 필터 밖의 PR(문서만 바꾼 PR)은 이 check 가 생기지 않으므로 required 로 걸 때 경로 조건을 함께 정한다.

### 실데이터 게이트 데이터셋 후보로 바꾸는 절차 (아직 적용 안 함)

현재 게이트 데이터셋(`pr_gate_cases.jsonl`)은 합성이다. 실제 로그 후보는 `data/ci/real/`(LogChunks CC BY 4.0, 83건, **잠정 라벨**, `SOURCES.md`)에 있다. 바꾸려면 아래 순서가 모두 필요하고, 순서를 건너뛰면 `arg/pr-eval` 이 `not_ready`/`fail` 이 된다.

1. 사람이 라벨을 검토·확정한다(특히 `other` 33건, 신뢰도가 낮아 뺀 24건은 제외했다). 확정본으로 파일과 지문을 갱신한다.
2. 서버 `pr-gate` 프로젝트에 새 데이터셋으로 등록하고(`POST /v1/projects/pr-gate/datasets`), approver 가 승인한다.
3. 저장소 variable `ARG_PR_GATE_DATASET_ID` 를 새 데이터셋으로, 워크플로의 `CASES` 를 `data/ci/real/pr_gate_real_cases.jsonl` 로 바꾸고 정책 임계값을 다시 맞춘다(5종 라벨·83건이라 허용 하락의 최소 감지 하락이 달라진다: `docs/policy-calibration.md`).
4. 같은 구성으로 A/A 를 몇 번 돌려 흔들림을 잰 뒤 승인한다.

## 2. 차단 이후 절차 (#195)

```
차단(fail/not_ready) ─▶ 사유 확인 ─▶ ① 원인 수정 → 재평가 ─▶ pass/warn
                                  └▶ ② 예외 승인(approver, 사유 필수) ─▶ 실효 pass(원래 결정은 남는다)
```

1. **사유 확인**: 결정의 `reasons` 에 규칙·심각도·메시지·`enforced` 가 있다(웹 '비교·결정' 탭, `GET /v1/projects/{slug}/comparisons/{comparison_id}/decisions` 또는 프로젝트 전체 `GET /v1/projects/{slug}/decisions`).
2. **고칠 수 있는 원인인가**:
   - `not_ready`(승인 부재·지문 불일치), 비교 불가, 형식 오류, 필수 지표 누락은 **예외 승인으로 풀 수 없다**(API 409). 원인을 고치고 다시 평가한다.
   - 승인된 임계값 위반(`fail`/`warn`)만 예외 승인 대상이다.
3. **① 수정 후 재평가**: 같은 데이터셋·판정 모델·반복 횟수로 head 를 다시 실행하고 base 와 다시 비교한다. 조건이 다르면 비교 불가(fail)가 된다.
4. **② 예외 승인**: approver 가 `POST /v1/projects/{slug}/decisions/{id}/override` 에 사유(10자 이상)를 적는다. viewer·evaluator 는 403.
   결정 레코드에는 원래 결정과 `overridden_by`·`override_reason` 이 함께 남는다.
5. **감사 기록 확인**: `GET /v1/projects/{slug}/audit`(approver 이상) 또는 웹 '감사 기록' 탭. 데이터셋·임계값 승인, 결정, 예외 승인이 `actor`·시각·대상과 함께 남는다(`decision.override` 의 상세에 사유와 원래 결정).

### 역할

| 동작 | viewer | evaluator | approver | admin |
|---|---|---|---|---|
| 결과·결정 보기 | ✓ | ✓ | ✓ | ✓ |
| 실행 요청·결과 업로드 | — | ✓ | ✓ | ✓ |
| 데이터셋·임계값 승인 | — | — | ✓ | ✓ |
| 예외 승인(override) | — | — | ✓ | ✓ |
| 감사 기록 조회 | — | — | ✓ | ✓ |

### 규제 환경에서
변경 전 시험, 승인, 예외 기록이 남으므로 변경 관리 통제(예: SOC 2 CC8)의 **근거 자료로 쓸 수 있다**. ARG 가 인증을 대신하지 않는다.

## 3. 게이트가 얼마나 막고 왜 막는가 (#169)

차단이 잦으면 팀이 required check 에서 빼 버린다. 끄기 전에 사유를 본다.
- API: `GET /v1/projects/{slug}/decisions/stats?since=2026-11-01&until=` (viewer 이상) — 판정별 건수·비율, 차단 비율(fail+not_ready), 예외 승인 수, **강제된** not_ready·fail·warn 사유를 규칙별로 센다(승인 전 참고용 위반은 세지 않는다).
- CLI: `arg gate-stats out/ --since 2026-11-01` — `arg gate --out`·`arg pr-check --out` JSON 을 읽어 같은 표를 낸다. pr-check 의 `not_run`(실행하지 못한 점검, 통과 아님)도 항목별로 센다. 기간은 파일 수정 시각 기준이다.
- 읽는 법: `approval.thresholds`·`approval.dataset` 이 많으면 1절 단계가 끝나지 않은 것이다. `metric.cost` warn 이 많으면 단가 미설정(`arg/prices.yaml`)이다.
- **오탐·미탐 표시(#183)**: 나중에 알게 된 사실로 approver 가 결정에 결과를 붙인다 — `POST /v1/projects/{slug}/decisions/{id}/outcome {"outcome": "false_positive"|"false_negative"|"correct", "note": "근거"}`. 결정 자체는 바뀌지 않고 감사 기록 `decision.outcome` 이 남는다. 오탐은 막거나 경고한 결정에만, 미탐은 통과시킨 결정에만 붙일 수 있다(그 밖은 422).
- 통계(`decisions/stats`, `arg gate-stats --api <서버> --project <slug>`)에 표시 건수·미표시 건수·오탐률(막거나 경고하고 표시된 결정 중 오탐)·미탐률(통과하고 표시된 결정 중 미탐)이 나온다. 분모는 **표시된** 결정이다 — 표시하지 않은 결정은 '정답'이 아니라 '모름'이다.
- **warn 과 관찰 모드(#338)**: warn 을 어느 분모에 넣을지는 `?warn_counts_as=`(CLI 파일 집계는 `--warn-counts-as`)로 고른다 — `both`(기본, 양쪽), `blocked`, `passed`, `by_approval`(승인 대기였던 warn 은 막은 것, 나머지는 통과). 관찰(observe) 모드 결정은 병합을 막지 않았으므로 두 분모에서 모두 뺀다(뺀 건수는 `rate_denominators.observe_excluded`).
- **버전 섞임(#338)**: 정책 버전(`by_policy`, 서버는 `이름@vN`), 평가 템플릿 지문(`by_template`), 데이터셋 지문(`by_dataset`)별 건수를 내고, 기간 안에 둘 이상이면 경고한다. 새 정책을 올려도 과거 결정이 가리키는 버전의 spec 은 바뀌지 않는다.

## 4. 재현 기록
운영(Zadara)에서 이 절차를 따라 한 결과는 각 이슈의 코멘트에 남긴다(#195, #196).
