# 토큰 미터링 (측정 · 한 줄 · 집계 · 예산 검사)

## 한눈에

모델·프롬프트를 바꿨을 때 **품질만이 아니라 토큰과 비용이 얼마나 변했는지를 같은 기록에서** 보여 주고, 저장된 결과 파일을 팀·에이전트별로 합산하며, 예산 상한을 넘으면 실행을 멈추거나 판정을 막는다. 이슈 #130. 근거: 1차 검증 피드백("기업 내에서 토큰을 너무 많이 쓰고 있다 → 토큰 미터링이 중요").

- **하는 일:** 측정과 검사. 결과 파일(JSON)과 정책(YAML)만 쓴다. **DB 스키마를 바꾸지 않는다.**
- **하지 않는 일:** 운영 트래픽의 팀별 영구 예산·알림·차단, 가상키, 조직/팀 귀속 DB. 이것들은 게이트웨이 영역이며 #22, #24, #45, #48 체인에 남아 있다(DB 스키마가 필요하고 다른 작업과 겹친다).
- **원칙:** 가격을 모르는 비용은 0이 아니라 **모름**이다. 모름이면 "절감"이라고 쓰지 않고, 비용 상한이 걸려 있으면 통과시키지 않는다(`not_ready`).

## 용어

| 용어 | 뜻 |
|---|---|
| 토큰 | 모델 응답이 알려 주는 입력(prompt)+출력(completion) 토큰 수. 추정값을 쓰지 않는다 |
| 비용 | 게이트웨이 응답 헤더의 호출 비용(USD). 가격이 등록되지 않은 모델은 `null` |
| 태그 | 결과 파일의 `run.tags`: `team`(쓴 팀), `agent`(평가한 에이전트). 소문자 영숫자·`_-`, 최대 64자 |
| 에이전트 호출 / 판정 호출 | 평가 대상 모델 호출 / 채점(judge) 모델 호출. 집계와 정책 예산은 둘을 더하고, 실행 가드는 에이전트 호출만 센다 |

## 1. 토큰 지표와 전후 한 줄

- 결과 JSON: 케이스별 `tokens` 지표, 요약 `tokens`(호출당 평균), `summary.usage` 에 `total_prompt_tokens`, `total_completion_tokens`, `total_tokens`, `n_calls`, `total_cost`(모르면 null), `run.evaluator.judge_tokens`.
- 비교: `arg compare` 가 `tokens` 행을 만든다(상대 %, 허용 오차 = 반복 편차 2배). 10% 이상 변하면 권고 문장이 붙는다: 토큰이 줄고 정확도 변화가 흔들림 범위 안이면 "절감 후보", 토큰이 줄었는데 정확도가 떨어졌으면 "절감이 품질을 깎은 것인지 검토".
- PR 코멘트·요약 맨 위 한 줄(`arg report`, `--gate 결정.json` 을 주면 판정 포함):

```
품질 90→90 (흔들림 범위) · 토큰 −35% · 비용 −30% · 판정 PASS
품질 90→88 · 토큰 −35% · 비용 모름(가격 미등록) · 판정 NOT READY     ← 가격을 모르면 '절감'이라고 쓰지 않는다
```

- 정책(`policies/default.yaml`): `tokens` 규칙은 호출당 토큰이 50% 넘게 늘면 **경고**(차단 아님, optional). 임계값은 다른 규칙과 같이 사람이 승인해야 효력이 있다.

## 2. 태그

```bash
arg run --ref head --model solar-mini4 --prompt ci_terse --team platform --agent triage
```

태그는 결과 파일에만 저장된다. 형식이 맞지 않으면 모델 호출 전에 종료 코드 2로 거부한다.

## 3. 실행 중 상한 (`arg run`)

```bash
arg run ... --max-total-tokens 300000 --max-cost-usd 0.5
```

- 상한에 닿으면 더 부르지 않고 **결과 파일을 쓰지 않은 채** 종료 코드 1.
- **한계:** 병렬 호출 때문에 상한을 조금 넘길 수 있다(최대 워커 수 x 호출 1회분). 판정 호출은 세지 않는다.
- 비용 상한은 가격이 등록된 모델에서만 쓸 수 있다. 미등록이면 시작 전에 거부한다.

## 4. 정책 예산 (`arg gate`)

```yaml
budget:                      # 선택. head 실행 총 사용량(에이전트 + 판정) 상한
  max_run_tokens: 2000000
  max_run_cost_usd: 5.0
  severity: fail             # warn | fail (기본 fail)
```

- 초과하면 해당 심각도의 이유가 붙는다. 다른 임계값과 같이 **승인 전에는 참고용**(차단하지 않음)이다.
- 비용 상한이 있는데 head 실행 비용을 알 수 없으면 `not_ready`(모름을 통과시키지 않음). 판정 호출이 없었다면 판정 비용은 0으로 확정된다.
- `arg gate --out` 결정 JSON 에는 어느 실행 쌍을 판정했는지(`compared`)가 기록된다.

## 5. 집계 (`arg usage`)

```bash
arg usage out/                                  # team,agent 별 실행·호출·토큰·비용 표
arg usage out/ --group team --since 2026-11-01 --until 2026-12-01
arg usage out/ --monthly-calls 100000           # 가정을 줄 때만 월간 차이를 계산(가정이라고 표시)
arg usage out/ --format json
```

- 입력: 결과 JSON, 비교 JSON, 결정 JSON(파일 또는 폴더). 같은 실행(run_id + created_at)은 한 번만 센다. `.raw.json` 은 건너뛴다.
- 비용 상태: `measured`(모두 앎) / `partial`(일부만 앎, 값은 **하한**) / `unknown`(전혀 모름, 표에는 "모름").
- **게이트를 통과(pass/warn)한 비교만** 호출당 토큰·비용 차이를 보여 준다. 결정 파일이 없는 비교는 세지 않는다. 이 값은 평가 실행 기준의 호출당 차이이며, 실제 월 절감액이 아니다.

## 6. 예산 파일 검사 (`arg usage --check`)

```yaml
version: 1
budgets:
  - {name: platform-monthly, team: platform, period: month, max_tokens: 10000000, max_cost_usd: 50}
  - {name: all-weekly, period: week, max_tokens: 5000000}
```

```bash
arg usage out/ --budgets examples/budgets.example.yaml --check      # 초과·확인 불가면 종료 코드 1
```

- 기간은 UTC 기준 현재 일/주(월요일 시작)/월. 상태: `ok` / `exceeded` / `unknown`(상한이 걸린 값을 일부 몰라서 확인 불가).
- **이것은 CI 등에서 돌리는 검사다.** 팀의 운영 호출을 실시간으로 막지 않는다.

## 7. 웹 사용량 보기 (읽기 전용)

- API: `GET /v1/projects/{slug}/usage?group=team,agent&since=&until=&limit=` — 프로젝트 viewer 이상. 성공한 실행의 **저장된 결과 요약**을 §5 와 같은 규칙으로 합산한다(DB 스키마 변경 없음, 최근 최대 1000건). 형식을 읽지 못한 실행은 `skipped_runs` 로 센다.
- 화면: 사이드바 "사용량". 묶는 기준(팀·에이전트 / 팀 / 에이전트 / 모델)을 고르면 표가 바뀐다. 비용이 "모름"이면 0원이 아니라 모름으로 보이고, 일부만 알면 "(하한)"이 붙는다.
- 묶는 기준에 `requester`(실행을 요청한 주체, #22)와 `api_key`(실행을 요청한 API 키 id, #24)도 쓸 수 있다. 파일 결과(`arg usage`)에는 이 값이 없어 '(없음)'이다. 세션·파일 토큰으로 요청한 실행은 `api_key` 가 '(키 아님)'이다.

## 7-0. 팀·조직 단위 집계 (#289)

프로젝트를 가로질러 합산한다. 프로젝트에 등록된 팀(`projects.team_id`, #28)과 조직(`projects.org_id`) 기준이며, 합산 규칙은 §5·§7 과 같다(같은 코드 `arg.usage` 를 쓴다).

- `GET /v1/orgs/{org}/teams/{team}/usage?group=project&since=&until=&limit=` — 그 팀에 배정된 모든 프로젝트. 응답에 `org`, `team`, `projects`(포함된 프로젝트 slug)가 붙는다.
- `GET /v1/orgs/{org}/usage?group=project_team&since=&until=&limit=` — 조직의 모든 프로젝트. 팀이 없는 프로젝트는 `(팀 없음)` 으로 묶인다.
- `limit` 은 프로젝트를 합쳐 **전체에서 최신순** 1000건까지(기본 500)다. 프로젝트마다가 아니다.
- 팀의 `org_id` 와 프로젝트의 `org_id` 가 다르면(데이터 불일치) 그 프로젝트는 팀 집계에 넣지 않고, 조직 집계에서는 `(팀 없음)` 으로 센다. 다른 조직의 팀 이름은 보이지 않는다.
- 비용은 가격을 모르면 0 이 아니라 `null`/`partial` 이다.
- 권한(읽기 전용, 감사 기록 없음): 팀 집계는 platform_admin, 그 조직의 org_admin, 그 팀의 team_admin(조직 멤버여야 함). 조직 집계는 platform_admin 과 org_admin. 그 밖의 사용자와 DB API 키는 조직·팀이 있든 없든 같은 403 이다(platform_admin 만 404).

**`team` 과 `project_team` 은 다르다.**

| 묶는 키 | 기준 | 어디서 |
|---|---|---|
| `team` | 결과 태그 `tags.team`(실행한 쪽이 적은 값) | 프로젝트 집계(§7), 파일 집계(§5), 조직 집계 |
| `project_team` | 프로젝트가 속한 팀 `projects.team_id` 의 slug | 조직 집계만 |
| `project` | 프로젝트 slug | 팀·조직 집계 |

`project_team` 은 팀 집계에서 의미가 없어 422 이다. 팀별 영구 예산·차단은 여전히 이 문서 범위 밖이다(#22 의 팀 축은 이 집계를 읽기 전용 지표로 쓴다).

## 7-1. 프로젝트 월 예산 (#48)

- 설정: `PUT /v1/projects/{slug}/budget {"monthly_budget_usd": 20, "reason": "…"}`(프로젝트 admin, 감사 기록 `project.budget`). `null` 이면 예산 없음. 조회: `GET /v1/projects/{slug}/budget`(viewer 이상).
- 집행 지점: **클러스터 실행을 만들기 직전**(`POST /runs`, 재시도 포함). 이번 달(UTC 1일부터) 사용액 + 이 실행 추정 비용이 예산을 넘으면 실행을 만들지 않고 422, 감사 기록 `run.budget_refused`. 매월 1일에 새 기간이 시작된다(리셋).
- 사용액: 성공한 실행의 에이전트 + 판정 비용(측정 또는 설정 단가 추정, #45) + 진행 중 실행의 추정치. 비용을 모르는 실행은 합계에서 빠지고 경고로 개수를 알린다.
- 추정: 케이스 × 반복 × (에이전트 1 + 판정 2 + 교차 판정 2) 호출 × 호출당 토큰(2026-11-16 Zadara 실측: 에이전트 385+41, 판정 약 432) × 단가. 교차 판정은 모든 케이스로 잡는다(상한 쪽).
- 단가가 없는 모델은 예산이 설정된 동안 거부한다(비용을 0 으로 보지 않는다).
- 외부(CI) 실행(`execute=false`)은 사용자 CI 의 키로 호출하므로 검사하지 않는다.
- 교차 판정 모델은 Job 과 같은 값(차트 `evalJob.crossJudge`, 비면 기본 gpt-6-luna)으로 추정한다. 그 모델의 단가가 없으면 예산이 설정된 동안 판정을 켠 실행은 거부된다.
- 클러스터에서 돌다 실패·시간 초과한 실행은 금액을 몰라 '비용 모름' 건수로 센다.
- 한계: 동시에 들어온 두 제출이 둘 다 통과할 수 있다(잠금 없음). 추정은 상한 쪽이지만 정확한 청구액이 아니다.

## 8. 아직 하지 않은 것 / 미검증

- 실제 모델 호출로 토큰·비용이 채워지는 것을 end-to-end 로 확인하지 않았다(합성 raw 와 기존 fixture 로 시험). 가격 등록은 LiteLLM 설정에서 인프라 담당이 한다.
- 웹 사용량 보기는 API 시험(SQLite)과 화면 단위 시험으로 확인했고, PostgreSQL 변형 시험은 DB가 없어 건너뛰었다(UNVERIFIED). 브라우저에서 실제 데이터로 눈으로 확인하지는 않았다.
- 조직 단위 귀속은 #28(멀티테넌시) 이후. 게이트웨이 가상키는 쓰지 않는다(Upstage 직접 호출에는 가상키가 없어 ARG API 키로 귀속한다).
- 월간 절감액은 사용자가 준 호출 수 가정에 의존하는 단순 곱셈이다.
