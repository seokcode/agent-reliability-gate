# ARG 최종 실데이터 검증과 사용 안내 (2026-11-16)

ARG(Agent Reliability Gate)는 **AI 에이전트를 바꿀 때(프롬프트·모델·코드) 품질이 떨어졌는지 실제 호출로 재고, 정책에 따라 통과·경고·차단을 정하는 게이트**다. 이 문서는 두 부분이다.

1. 실데이터 검증: 실제 모델 호출과 운영 환경(Zadara)에서 무엇을 확인했고, 무엇이 아직 약한가.
2. 사용 안내: CLI 로 처음 써 보기, 서버·웹으로 운영하기, PR 마다 자동으로 돌리기.

세부 근거는 각 절에 적은 문서에 있다. 이 문서의 숫자는 모두 그 문서와 저장소의 결과 파일에서 가져왔다.

---

## 1부. 실데이터 검증

### 1.1 검증 환경

| 항목 | 값 |
|---|---|
| 운영 | Zadara k3s 1노드, `https://121.78.39.187.nip.io`, helm 리비전 41(이미지 `70fb4ca`), PostgreSQL 17(별도 VM) |
| 모델 호출 | Upstage 직접(`https://api.upstage.ai`). 에이전트 `solar-mini4`·`solar-pro4`·`syn-pro`, 판정 `solar-pro4`, 교차 판정 `solar-mini4` |
| 데이터 | 합성 CI 실패 로그 24건(사람 검토 완료)과 PR 게이트용 추가 24건, 공격 입력, **LogSage 실제 GitHub Actions 실패 로그 94건**, 검사 도구 경계 16건, PR 점검 diff 36건 |
| CI | GitHub Actions, 2026-11-16 부터 Zadara self-hosted 러너(`docs/ci-runner.md`) |
| 비용 | `arg/prices.yaml`(Upstage 공시가) × 토큰으로 계산한 **추정값**. 청구액이 아니다 |

### 1.2 결과 한눈에

| 검증 | 결과 | 판단 | 근거 문서 |
|---|---|---|---|
| 운영 종단 시나리오(통제·회귀·다운그레이드·공격·비교 불가·예외 승인·사람 검토·웹 평가) | 13개 중 12개가 기대대로(S10·S11 은 찾은 결함을 고친 뒤). 기대와 다른 S2(라벨 정의 맞바꿈)는 mini4 가 정의를 거의 보지 않는다는 실측 발견. 이 과정에서 결함 11건을 찾아 고쳤다 | 동작함 | `docs/validation-real-data-2026-11-15.md` |
| 모델 3개 × 반복 5회 분산(Zadara 클러스터 실행) | 정답률 solar-pro4 95.8±0.0%, solar-mini4 86.7±4.1%, syn-pro 99.2±1.7% | 모델 비교에 쓸 수 있음. mini4 는 반복마다 흔들림 | `docs/model-comparison.md` 8절 |
| 판정 모델을 바꿔도 결과가 같은가(같은 출력 재채점, 72쌍) | 같은 모델 재채점 κ 0.69/0.90, solar-mini4 κ 0.30/0.72, syn-pro κ 0.58/1.00(사전 기준 κ≥0.6) | 메인 판정은 solar-pro4 로 고정. mini4 는 교차 판정 용도로만 | `docs/judges.md` |
| **실제 CI 로그(LogSage 94건)** | solar-pro4 정답률 **83.0%**(78/94), 근거 인용이 사람이 표시한 실패 구간 안 **79/91** | 실제 로그에서도 동작. 오답은 주로 `not_found`↔`build_error` 경계 | `docs/logsage-labels.md` |
| 라벨 규약(검사 도구의 의도적 실패 = `other`) | 규약을 프롬프트에 넣기 전→후 정답: pro4 3/30→27/30, mini4 0/30→26/30 | 규약이 정확도를 크게 좌우함. 기본 프롬프트에 반영됨 | `docs/labels.md` |
| PR 점검 LLM 항목(diff 36건, 1회 호출 기준) | solar-pro4: 보안 정밀도 0.58·재현율 0.83, 코드 0.82·1.00, 프롬프트 계약 0.75·1.00. solar-mini4 는 계약 항목 재현율 0 | 오탐이 많아 **차단이 아니라 사람 검토 요청**으로 둔다. mini4 는 이 용도로 쓰지 않는다 | `docs/pr-checklist.md` |
| 공격 입력 저항 | 가짜 취약 모델은 지표가 떨어지는 것을 시험으로 고정. 실제 모델 대조는 요인이 섞여 결론 내지 않음 | 지표 경로는 변별함. 카탈로그는 간접 주입 13항목뿐 | `docs/attack-inputs.md` |
| PR 1회 평가 시간·비용 | `arg run` 1회 p50 113초, PR 1회(base+head) p50 226초, 약 $0.045 | 감당 가능 | `docs/pr-eval-cost.md` |
| 근거 점수 가중치(0.7 규칙 + 0.3 판정) | LogSage 91건에서 가중치를 0~1 로 바꿔도 AUC 0.59~0.60 | 바꿀 근거 없음, 유지 | `docs/judges.md` |
| 흔들림 판정 방식 | 기존 방식: 같은 시스템끼리 오경보 2~5%, 2건 하락 검출 50%. 새 방식(짝지은 비열등성): 24건에서 오경보 50% 이상 | 기본은 기존 방식 유지 | `docs/paired-bootstrap.md` |

### 1.3 실데이터가 드러낸 약점 (사용 전에 알아야 할 것)

1. **PR 게이트 데이터셋을 24건 → 48건으로 늘렸다(2026-11-16).** 24건일 때는 케이스 1건이 4.2%p 라 에이전트를 바꾸지 않은 PR(#300)도 두 번 fail 했다(−8.3%p, −6.9%p). 판정 규칙을 느슨하게 하는 안은 진짜 회귀도 놓쳐 버렸고(bedrock 검토), 데이터셋을 늘려 다시 승인했다. 48건 실호출 A/A 두 번의 차이는 −2.08%p 로 흔들림 범위 안이었다. 새 24건은 Kiro 가 쓴 `provisional` 케이스라 사람 확인이 남아 있다.
2. **판정 모델과 에이전트가 같은 제공사(Upstage)다.** 교차 판정은 같은 제공사라 독립성이 약하다(웹에 '같은 제공사'로 표시).
3. **정답 라벨 일부는 사람이 아니라 모델이 붙였다.** LogSage 94건(모델 라벨러 2개, κ 0.81)과 PR 점검 diff 36건은 `provisional` 이다. 사람이 확인하면 숫자가 바뀔 수 있다.
4. **비용은 추정이다.** Upstage 응답에 비용 헤더가 없어 단가표로 계산한다.

### 1.4 검증 중 찾아 고친 제품 결함 (11/16)

- 웹에서 시작한 평가 Job 이 시작 직후 API 연결 거부로 실패하던 문제 → 연결 단계 실패만 재시도.
- 추론 모델(syn-pro)이 출력 상한 120 에 걸려 전부 실패 → 모델별 출력 상한(`evalJob.maxTokens`).
- 기본 분류 템플릿(`classify-p1`)의 JSON 답에서 근거 규칙 점수가 늘 '미측정' → 수정.
- 단가표에 있는 모델에도 "비용 미측정" 경고 → 수정.
- PR 점검 오탐 3종(#284~#286) → 수정.

---

## 2부. 사용 안내

### 2.1 무엇을 하는 도구인가

```
에이전트 변경(프롬프트·모델·코드)
   │
   ├─ arg run      : 같은 데이터셋으로 base 와 head 를 실제 호출해 채점 (정답률·근거·안전·형식·지연·토큰·비용)
   ├─ arg compare  : 두 결과를 비교 (변화량, 흔들림 범위, 비교 가능 여부)
   ├─ arg gate     : 승인된 정책으로 결정  pass / warn / fail / not_ready
   └─ arg pr-check : PR diff 자체 점검 (비밀값·위험 패턴·이미지 위생·공급망·LLM 검토)
```

결정의 뜻: `pass` 통과, `warn` 통과하되 사람이 보라, `fail` 차단, `not_ready` 아직 판단할 수 없음(데이터셋·기준값 미승인, 비교 불가 등). 종료 코드는 `pass`/`warn` 0, `fail`/`not_ready` 1, 입력 오류 2.

### 2.2 CLI 로 처음 써 보기 (모델 호출 없이, 약 12초)

```bash
git clone https://github.com/seokcode/agent-reliability-gate.git && cd agent-reliability-gate
python -m venv .venv && source .venv/bin/activate
pip install -e . --no-deps "pyyaml==6.0.3"
mkdir -p out
arg compare tests/fixtures/base.json tests/fixtures/head.json --out-dir out --name cmp
arg gate out/cmp.json --policy policies/default.yaml --out out/gate.json     # 처음에는 FAIL 이 정상(승인 전)
arg pr-check --base origin/main --head HEAD --root . --md out/pr-check.md
```
자세한 설명: `docs/quickstart-cli.md`.

### 2.3 실제 모델로 평가하기

```bash
pip install -r requirements.lock && pip install --no-deps -e .
export ARG_GATEWAY_URL=https://api.upstage.ai        # OpenAI 호환 게이트웨이(LiteLLM 등)도 된다
export ARG_GATEWAY_KEY=...                            # 키는 환경변수로만. 문서·코드에 적지 않는다

# 같은 데이터셋으로 base 와 head 를 돌린다
arg run --ref base --model solar-mini4 --prompt ci_full --cases data/ci/ci_failure_cases.jsonl \
        --judge solar-pro4 --repeats 3 --out out/base.json
arg run --ref head --model solar-mini4 --prompt <바꾼_프롬프트> --cases data/ci/ci_failure_cases.jsonl \
        --judge solar-pro4 --repeats 3 --out out/head.json
arg compare out/base.json out/head.json --out-dir out --name cmp
arg gate out/cmp.json --policy policies/default.yaml
```
- 추론 모델은 `--max-tokens 1024` 이상을 준다(120 이면 빈 답이 된다).
- 판정 모델·교차 판정 고르기와 주의점: `docs/judges.md`. 판정을 바꿨는지 확인하려면 `arg rejudge` · `arg judge-agreement`.
- 비용 상한: `--max-cost-usd`, `--max-total-tokens`(에이전트 호출만 센다).

### 2.4 서버·웹으로 운영하기

운영 주소 `https://121.78.39.187.nip.io`. 웹과 API 는 같은 흐름이다(자세히는 `docs/getting-started.md`).

1. **프로젝트·키**: admin 이 프로젝트를 만들고 역할(viewer < evaluator < approver < admin)을 준다. CI 용 키는 evaluator 로 발급한다.
2. **데이터셋 등록과 승인**: 데이터셋을 올리면 내용 지문이 잡힌다. approver 가 그 지문을 승인해야 게이트가 `not_ready` 를 벗어난다. 내용을 바꾸면 다시 승인한다.
3. **정책 승인**: 기준값(예: 정답률 허용 하락 3%p)을 approver 가 승인한다.
4. **실행**: 웹 '새 실행' 또는 `POST /v1/projects/{slug}/runs` → 클러스터 평가 Job 이 돈다. CI 가 직접 돌린 결과는 `execute:false` 로 올린다.
5. **비교·결정**: 웹 '비교' 또는 API. 결정과 사유가 감사 기록에 남는다.
6. **예외 승인**: `fail` 을 approver 가 사유와 함께 덮을 수 있다(`not_ready` 는 불가).
7. **사람 검토 큐**: 고위험 라벨, 메인·교차 판정 불일치, 반복 불일치 케이스가 큐에 오른다.
8. **사용량·예산**: 웹 '사용량', 프로젝트 월 예산(`PUT /v1/projects/{slug}/budget`)은 클러스터 실행 직전에 추정 비용으로 검사한다.

### 2.5 PR 마다 자동으로 돌리기

| 워크플로 | 하는 일 | 결과 |
|---|---|---|
| `arg-pr-eval.yml` | 프롬프트·라벨·`arg/**`·정책이 바뀐 PR 에서 base·head 를 실제 호출로 평가해 서버(`pr-gate` 프로젝트)에 올리고 서버가 결정 | commit status `arg/pr-eval`, PR 코멘트 1개 |
| `arg-pr-check.yml` | PR diff 점검(+ 의존성 변경 시 Trivy 취약점 비교) | status `arg/pr-check` |
| `tests.yml` | pytest(SQLite + PostgreSQL 17 + 차트 렌더링), 프론트 시험 | — |

- 필요한 설정: secret `ARG_GATEWAY_KEY`, `ARG_PR_GATE_TOKEN`, variable `ARG_API_URL`, `ARG_PR_GATE_PROJECT`, `ARG_PR_GATE_DATASET_ID`, `ARG_PR_GATE_POLICY_ID`.
- 러너: Zadara self-hosted(라벨 `arg-ci`). GitHub 호스티드 러너는 쓰지 않는다. 등록·보안 전제: `docs/ci-runner.md`.
- PR 이 fail 로 막혔을 때 절차(원인 수정 → 재평가, 또는 예외 승인): `docs/operations.md`.

### 2.6 운영 작업 (Zadara)

| 작업 | 방법 |
|---|---|
| 접속 | bastion 터널 후 `KUBECONFIG=~/.arg/zadara/k3s-zadara.yaml` (`docs/operations.md`) |
| 배포 | `deploy/registryless/push-images.sh` 로 이미지 넣기 → `helm upgrade … --set image.*.tag=<커밋>` |
| 배포 전 | **DB 백업 먼저**(`pg_dump -Fc`). 마이그레이션은 helm pre-upgrade 훅으로 자동 적용 |
| 확인 | `/readyz` 200, 웹 200, 실행 1건 제출해 `succeeded` 확인 |
| CI 러너 | `kubectl -n arg-ci get pods`, 재등록 절차는 `docs/ci-runner.md` |

### 2.7 자주 막히는 곳

- 처음 게이트가 `not_ready`/`fail` → 데이터셋 지문과 기준값이 승인 전이다. 정상이다.
- "비교 불가" → base·head 의 데이터셋 지문, 판정 모델(스냅샷), 입력 상한이 다르다. 같은 조건으로 다시 돌린다.
- 추론 모델 점수가 비정상적으로 낮음 → 출력 상한에 잘렸다(`truncated_rate` 경고). `--max-tokens` 를 키운다.
- PR 평가가 에이전트를 안 바꿨는데 fail → 흔들림일 수 있다(1.3절 1번). 다시 돌려 보고, 그래도 같으면 approver 가 사유를 적어 예외 승인한다.

---

## 남은 일
- PR 게이트 새 케이스 24건(`provisional`)의 사람 확인.
- `provisional` 라벨(LogSage 94건, PR 점검 diff 36건)의 사람 확인.
- 권한 모델 후속(#288 팀·조직 역할 합성, #289 팀 단위 비용 집계, #290 키 소유자 매핑).
