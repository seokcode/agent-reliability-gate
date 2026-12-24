# founder-skill 100개 시나리오 평가

평가 대상: [Jakeschincariol/founder-skill](https://github.com/Jakeschincariol/founder-skill) `fd9385b` (v1.0.0, MIT) · 평가일: 2026-12-21 · 추적 이슈: [#495](https://github.com/seokcode/agent-reliability-gate/issues/495)

## 한 줄 결론

**계산 도구의 수학은 정확하지만, 입력 검증·상태 관리·`Profitable` 판정 로직에 신뢰를 막는 결함이 있습니다. 초기 아이디어의 반론·가격대 탐색용으로는 쓸 만하고, `founder-plan`의 판정을 투자·계약 결정 근거로 쓰기에는 아직 이릅니다.**

| 판정 | 건수 |
| --- | ---: |
| ✅ PASS (기대와 일치) | 61 |
| ❌ ISSUE (결함/설계 공백) | 29 (높음 4 · 중간 14 · 낮음 11) |
| 📝 NOTE (한계·참고) | 14 |
| 합계 | 104 (시나리오 100 + 실제 LLM 실행 4) |

## 평가 범위와 방법 (정직한 한계 포함)

founder-skill은 11개 스킬로 구성됩니다. **4개는 실제 Python 도구**(`unit_economics.py`, `panel.py`, `van_westendorp.py`, `compile.py`)이고, **7개는 LLM에게 주는 지시문**(board, competitors, offer, marketing, brand, ops, launch)입니다.

- **시나리오 100개 = 도구를 사용자가 쓰는 방식 그대로 CLI로 실제 실행**(`python3 -I`, 시나리오마다 새 임시 폴더): CFO 28 · 패널 28 · 가격 17 · 플랜 12 · E2E 8 · 정적 검토 7.
- **E2E 8개의 구매자 답변은 규칙 기반 합성 데이터**입니다(LLM 아님). 도구 체인이 끊기지 않는지만 봅니다. 구매 성향의 현실성은 평가하지 않았습니다.
- **추가 4개(R01~R04)는 실제 LLM**: SKILL.md 지침대로 `general-purpose` 서브에이전트(haiku) 10명을 한 wave로 실행했습니다(예시 말차 카페, seed 7).
- **실행하지 않은 것**: 위 7개 지시형 스킬(board·competitors·offer·marketing·brand·ops·launch)의 LLM 산출물 품질은 평가하지 않았습니다. 저장소 정합성(S01~S07)과 지시문 검토만 했습니다. 100개 시나리오의 'LLM 평가'가 아니라 '도구 평가'라는 점을 분명히 합니다.
- 저장소 자체 테스트 29개는 모두 통과했고, README 예시 숫자(contribution $4.76, 186잔, 38%, $93,926, 8개월, $34,092)는 정확히 재현됐습니다(C01).

## 영역별 결과

| 영역 | PASS | ISSUE | NOTE |
| --- | ---: | ---: | ---: |
| CFO (unit_economics.py) | 19 | 7 | 2 |
| 소비자 패널 (panel.py) | 15 | 12 | 1 |
| 가격 (van_westendorp.py) | 9 | 5 | 3 |
| 플랜 판정 (compile.py) | 7 | 4 | 1 |
| End-to-end 파이프라인(합성 구매자) | 6 | 0 | 2 |
| 정적 검토(SKILL.md·저장소) | 4 | 0 | 3 |
| 실제 LLM 서브에이전트 10명 | 1 | 1 | 2 |

## 잘 된 점

- **수학이 정확합니다.** 무작위 300개 입력을 독립 재구현과 대조해 손익분기·연 이익·회수월·필요현금이 300/300 일치했습니다(C28). 같은 시드는 같은 패널을 만들고(P02, P03), 세그먼트·행동 쿼터는 정확히 배분됩니다(P01).
- **범위를 정직하게 밝힙니다.** '시뮬레이션 구매자는 고객이 아니다', '구매율은 상한', '법률·세무 조언 아님'을 README·결과물에 반복 표기합니다. 보드 렌즈는 실존 인물의 직접 인용·보증을 금지하고 실제로 지킵니다(S05).
- **의존성이 없습니다.** 표준 라이브러리만 쓰고 네트워크 import가 없으며 Python 3.8 문법과 호환됩니다(S01). 도구는 에이전트 대신 답하지 않고 장부만 맡는 설계라 검증하기 쉽습니다.
- **LLM 서브에이전트가 스키마를 잘 지켰습니다.** 실제 10명 모두 유효한 JSON을 직접 작성했고 추가 키가 없었습니다(R01).

## 핵심 결함 (높음 4건)

### L03 · 숫자만 있고 패널 결과 없음 ([#466](https://github.com/seokcode/agent-reliability-gate/issues/466))

패널을 한 번도 돌리지 않았는데 'Verdict: Profitable'(exit 0) 판정. README는 'enough of the panel buys'를 조건으로 명시하나 패널 부재는 조용히 건너뜀 → 가장 위험한 오판

**수정 방향:** 패널 결과가 없으면 verdict를 'Unvalidated demand'(또는 Not yet)로 하고 Profitable을 금지; 또는 체크 4를 필수로.

### L05 · 패널 3명만 답하고 전원 구매(3/3=100%) ([#468](https://github.com/seokcode/agent-reliability-gate/issues/468))

3명 응답(100명 중)만으로 구매율 100% → Profitable. 최소 응답 수 검증 없음

**수정 방향:** results.json의 answered/dealt 비율을 검사(예: <80%면 ✗)하고 최소 응답 수(예: 20) 요구.

### P27 · 재-init(다른 pitch·시드) 시 이전 답변 잔존 ([#445](https://github.com/seokcode/agent-reliability-gate/issues/445))

재-init 후에도 이전 답변 100건이 '유효'로 남음(check: 'all answers present and valid' / prompts: 'every buyer has a valid answer. Next: panel.py tally'). 새 pitch로 재테스트해도 구매율이 40% → 40%로 그대로 재사용됨. founder-offer의 '재테스트' 절차가 조용히 무의미해짐

**수정 방향:** init 시 기존 panel/answers·briefs가 있으면 --force 없이는 거부하거나 삭제. 더 안전하게는 panel.json의 pitch 해시를 답변 파일에 기록·대조.

### R02 · 실제 패널 10명: 오픈 특가가 구매 의사를 지배 ([#492](https://github.com/seokcode/agent-reliability-gate/issues/492))

예시 pitch(오픈 주간 $4.95 + 정가 $6.50)로 10명 실행: 6 buy · 4 pass(60%). 그러나 buy 6명 중 5명이 '$4.95 오픈 특가라서 한두 번 시도'(P003/P004/P005/P008/P009)이고 1명은 '한 번만 시도'(P002). 첫 달 구매횟수는 최대 2회(평균 1.8회)이며 정가에서 주 4회 이상 사는 사람은 0명. 그런데 buys 불리언은 '특가 체험'과 '정가 정착'을 구분하지 않아 compile.py 기준(25%)을 60%로 통과하고, 같은 예시의 CFO 입력은 하루 383잔(≈ 정착 고객 다수)을 가정함

**수정 방향:** brief의 buys를 정가 기준으로 정의하거나 두 필드로 분리('buys_at_regular_price', 'would_try_at_promo'). pitch 예시에서 프로모를 분리하고 compile.py는 정가 기준 구매율만 사용.

**왜 서로 연결된 문제인가:** `compile.py`는 (1) 패널이 없어도, (2) 3명만 답해도, (3) 다른 사업의 결과가 섞여도 `Profitable`을 내고(L03·L05·L10), 패널은 재-init 후에도 이전 답변을 재사용하며(P27), 구매 의사 자체가 오픈 특가에 좌우됩니다(R02). 판정이 가장 믿음직해 보이는 지점에 방어선이 없습니다.

## 중간 심각도 결함 요약

| ID | 이슈 | 내용 |
| --- | --- | --- |
| C10 | [#400](https://github.com/seokcode/agent-reliability-gate/issues/400) | price를 문자열 통화표기 "$6.50"로 입력 |
| C11 | [#401](https://github.com/seokcode/agent-reliability-gate/issues/401) | ramp_per_day 11개 / 비숫자 포함 |
| P10 | [#428](https://github.com/seokcode/agent-reliability-gate/issues/428) | income 입력 오류: 순서 뒤집힘 / 요소 1개 / '50k' 문자열 |
| P13 | [#431](https://github.com/seokcode/agent-reliability-gate/issues/431) | customer.json이 깨진 JSON |
| P20 | [#438](https://github.com/seokcode/agent-reliability-gate/issues/438) | 이미 유효한 답이 있는 버이어에 save가 잘못된 응답을 받음 |
| P22 | [#440](https://github.com/seokcode/agent-reliability-gate/issues/440) | 답변 파일이 JSON null / 숫자 / 객체배열 |
| P23 | [#441](https://github.com/seokcode/agent-reliability-gate/issues/441) | 답변에 페르소나 키(segment/income) 에코 |
| P24 | [#442](https://github.com/seokcode/agent-reliability-gate/issues/442) | reason이 null/숫자인 답변 |
| P28 | [#446](https://github.com/seokcode/agent-reliability-gate/issues/446) | '같은 시드 + --quick(n=20)'이 100명 패널과 비교 가능한가 |
| V04 | [#450](https://github.com/seokcode/agent-reliability-gate/issues/450) | 엑셀이 저장한 UTF-8 BOM CSV |
| V06 | [#452](https://github.com/seokcode/agent-reliability-gate/issues/452) | 통화표기: '$5.50', '1,200', 유럽식 '6,50' |
| V10 | [#456](https://github.com/seokcode/agent-reliability-gate/issues/456) | 이상치 1건(too_expensive=5000)이 해상도를 무너뜨리는가 |
| L09 | [#472](https://github.com/seokcode/agent-reliability-gate/issues/472) | 깨진 numbers.json / 필수키 누락 results.json |
| L10 | [#473](https://github.com/seokcode/agent-reliability-gate/issues/473) | 서로 다른 사업의 numbers.json과 panel results.json |

공통 패턴 두 가지: **(1) 잘못된 입력이 깔끔한 오류 대신 traceback**(C10, C11, P10, P13, P22, P24, L09 …), **(2) 하위 에이전트 답변을 신뢰하는 지점의 방어 부족**(P22 비객체 JSON, P23 페르소나 키 덮어쓰기, P24 null reason). 후자는 LLM이 형식을 어길 때 100명 패널 전체 집계가 중단되므로 실사용에서 가장 먼저 만날 문제입니다.

## 사용 권고

| 용도 | 판단 |
| --- | --- |
| 아이디어 초기에 반론·세그먼트·문구 후보를 빠르게 뽑기 | **적합**. `--quick`(20명)이면 충분, 토큰은 buyer당 약 75k(R03) |
| 단가·손익분기·현금 필요액 계산(`founder-cfo`) | **적합**. 입력만 정확하면 신뢰 가능. 비달러 통화·구독 모델은 우회 필요(C22, C03) |
| 가격 범위 탐색(`founder-pricing`) | **조건부**. 실제 설문 CSV에 쓸 때 BOM·쉼표 소수·이상치에 주의(V04, V06, V10) |
| `founder-plan`의 `Profitable` 판정을 근거로 의사결정 | **부적합(현 상태)**. 패널 부재·소표본·타 사업 혼입을 막지 못함(L03, L05, L10) |
| 수요 검증의 대체 | **불가**. 실제 패널에서도 구매 의사의 대부분이 오픈 특가 체험이었음(R02). README 말대로 실고객 테스트가 필요 |

## 수정 우선순위 제안

1. `compile.py`: 패널 결과 필수·최소 응답 수·사업명 대조·JSON 오류 처리(L03, L05, L10, L09)
2. `panel.py`: 재-init 시 답변 초기화 또는 거부, 답변 검증 강화(P27, P22, P23, P24, P20)
3. `buys` 정의를 정가 기준으로 분리(R02) — 지표 설계 변경이라 README·SKILL·brief를 함께 수정
4. 입력 검증 일괄 정리: 수치 변환 실패를 도구별 Error로(C10, C11, C13, P10, P11, P13, P16)
5. 호환성: CSV BOM·헤더 정규화·쉼표 소수(V04, V05, V06), 통화 필드(C22)
6. 회귀 테스트: 이번 ISSUE 항목을 테스트로 고정(S02)

> 위 수정은 업스트림 저장소에 제출하지 않았습니다. 이슈는 이 저장소에서 평가 기록과 도입 판단용으로만 관리합니다. 2026-12-24 에 남은 이슈를 "not planned" 로 닫았습니다. 원본의 결함이 고쳐졌다는 뜻이 아닙니다. 같은 결함이 있던 우리 `tools/adoption_panel/panel.py` 만 고쳤습니다(`6be3931`).

## 재현 방법

```bash
git clone https://github.com/Jakeschincariol/founder-skill.git  # fd9385b
cd docs/evaluations/founder-skill
FOUNDER_SKILL_REPO=<위 클론 경로> python3 run_all.py     # 시나리오 100개 실행, results.json 생성
python3 gen_report.py                                     # R01~R04 병합, final.json 생성
```

`final.json`은 이번 평가의 확정 결과입니다. R01~R04는 서브에이전트 10명 실행 결과를 수동으로 정리한 항목이라 `gen_report.py`에 고정 기록돼 있습니다.

## 전체 시나리오 표

### CFO (unit_economics.py)

| ID | 이슈 | 판정 | 심각도 | 시나리오 | 관찰 |
| --- | --- | --- | --- | --- | --- |
| C01 | [#391](https://github.com/seokcode/agent-reliability-gate/issues/391) | ✅ |  | README 예시(말차 카페) 숫자 재현 | 일치 (4.76, 186.0, 38, 93926, 8, 34092), --out 보고서 생성 |
| C02 | [#392](https://github.com/seokcode/agent-reliability-gate/issues/392) | ✅ |  | 고정 판매량(ramp 없음) 카페: 독립 계산과 대조 | break-even 66.67, margin 26.7%, Y1 $57600 일치 |
| C03 | [#393](https://github.com/seokcode/agent-reliability-gate/issues/393) | 📝 | 낮음 | SaaS(client-month, 이탈 없음) 모델링 | 계산은 됨(Y1 $-18225, 손익분기 279). 단 '일당 판매량'을 월 활성 고객수로 우회해야 하고 이탈(churn)·누적 구독 개념이 없어 고객이 매달 새로 팔리는 것처럼 계산됨 |
| C04 | [#394](https://github.com/seokcode/agent-reliability-gate/issues/394) | ✅ |  | 드롭쉬핑(마진 얇음) | 정상 보고. 얇은 마진 시나리오 표 포함 |
| C05 | [#395](https://github.com/seokcode/agent-reliability-gate/issues/395) | ✅ |  | B2B 컨설팅(월 22영업일, 소량 고단가) | break-even 0.186/일 (소수 판매량 허용) |
| C06 | [#396](https://github.com/seokcode/agent-reliability-gate/issues/396) | ❌ | 낮음 | 가격 < 변동비(건당 손실) | 보고서에 'inf' 문자열 노출: ['- Break-even needs inf units a day but capacity is 100.'] |
| C07 | [#397](https://github.com/seokcode/agent-reliability-gate/issues/397) | ✅ |  | 공헌이익 정확히 0 | breakeven=null(never) |
| C08 | [#398](https://github.com/seokcode/agent-reliability-gate/issues/398) | ✅ |  | 고정비 0 | break-even 0, 회수 1개월 |
| C09 | [#399](https://github.com/seokcode/agent-reliability-gate/issues/399) | ✅ |  | price 누락 / 0 / 음수 | 모두 exit 2 (누락:rc=2, 0:rc=2, -5:rc=2) |
| C10 | [#400](https://github.com/seokcode/agent-reliability-gate/issues/400) | ❌ | 중간 | price를 문자열 통화표기 "$6.50"로 입력 | traceback으로 종료: rc=1 CRASH(ValueError: could not convert string to float: '$6.50') |
| C11 | [#401](https://github.com/seokcode/agent-reliability-gate/issues/401) | ❌ | 중간 | ramp_per_day 11개 / 비숫자 포함 | 11개 길이 오류=정상 / 비숫자 입력=crash(ValueError: could not convert string to float: 'abc') |
| C12 | [#402](https://github.com/seokcode/agent-reliability-gate/issues/402) | ✅ |  | variable 항목에 cost 누락 / 'free' | 둘 다 exit 2 + 메시지 |
| C13 | [#403](https://github.com/seokcode/agent-reliability-gate/issues/403) | ❌ | 낮음 | days_per_month = 0 | ZeroDivisionError traceback: ZeroDivisionError: division by zero |
| C14 | [#404](https://github.com/seokcode/agent-reliability-gate/issues/404) | ❌ | 낮음 | 음수 비용(리베이트 등)·음수 판매량 입력 | 음수 변동비·음수 판매량을 그대로 받아 계산(rc=0, 공헌이익 12.00, Y1 -79200). 경고 없음 |
| C15 | [#405](https://github.com/seokcode/agent-reliability-gate/issues/405) | ✅ |  | capacity가 plan·break-even보다 작음 | capacity 경고 2종 출력 |
| C16 | [#406](https://github.com/seokcode/agent-reliability-gate/issues/406) | ✅ |  | ramp만 있고 plan_per_day 없음 | plan=120(마지막 달) |
| C17 | [#407](https://github.com/seokcode/agent-reliability-gate/issues/407) | ✅ |  | --price what-if = 파일 수정과 동일 | 동일 결과 |
| C18 | [#408](https://github.com/seokcode/agent-reliability-gate/issues/408) | ✅ |  | --volume 0.8 vs 보고서 'Volume -20%' 행 | Y1 이익 일치 ($76320) |
| C19 | [#409](https://github.com/seokcode/agent-reliability-gate/issues/409) | ❌ | 낮음 | --json이 엄격한 JSON인가(판매량 0, 손실 구조) | --json 출력에 비표준 토큰 '-Infinity' 포함: 엄격한 JSON 파서(jq 등)는 거부 |
| C20 | [#410](https://github.com/seokcode/agent-reliability-gate/issues/410) | ✅ |  | 시작비 0 + 첫 달 흑자 | $0 정상 표기 |
| C21 | [#411](https://github.com/seokcode/agent-reliability-gate/issues/411) | ✅ |  | 영업이익은 흑자지만 시작비를 1년 내 회수 못함 | 회수 불가 경고 출력 |
| C22 | [#412](https://github.com/seokcode/agent-reliability-gate/issues/412) | ❌ | 낮음 | 한국 분식집(원화 6,500원, 단위 '인분') | 계산·UTF-8 한글은 정상(rc=0). 그러나 통화가 '$'로 하드코딩되어 보고서가 '$6,500.00', '$7,500,000'로 출력됨. 원화/엔화/유로 사용자는 해석을 오도할 수 있음 |
| C23 | [#413](https://github.com/seokcode/agent-reliability-gate/issues/413) | 📝 | 낮음 | 단위 영어 복수형 (box, client-month) | 복수형을 단순 's' 붙임: '- **Break-even: 17 boxs a day.** Below that you lose money every month.'. 사소하지만 box/batch/class 등에서 어색 |
| C24 | [#414](https://github.com/seokcode/agent-reliability-gate/issues/414) | ✅ |  | 손익분기가 정확히 정수일 때 부동소수점 올림 오차 | 10으로 표기 |
| C25 | [#415](https://github.com/seokcode/agent-reliability-gate/issues/415) | ✅ |  | 잘못된 입력 파일: 없음 / 깨진 JSON / 최상위가 배열 | 3종 모두 exit 2 |
| C26 | [#416](https://github.com/seokcode/agent-reliability-gate/issues/416) | ✅ |  | 민감도 표: 가격 -10%로 공헌이익이 음수가 되는 경우 | never 표기 정상 |
| C27 | [#417](https://github.com/seokcode/agent-reliability-gate/issues/417) | ✅ |  | 초대형 수치(1e12) 포맷 | 정상 포맷 |
| C28 | [#418](https://github.com/seokcode/agent-reliability-gate/issues/418) | ✅ |  | 차분 테스트: 무작위 300개 입력을 독립 재구현과 대조 | 300/300 일치 |

### 소비자 패널 (panel.py)

| ID | 이슈 | 판정 | 심각도 | 시나리오 | 관찰 |
| --- | --- | --- | --- | --- | --- |
| P01 | [#419](https://github.com/seokcode/agent-reliability-gate/issues/419) | ✅ |  | 예시 고객으로 100명 배분: 세그먼트·행동 쿼터 정확도 | 쿼터 정확 {'Early-career professional': 45, 'High earner': 15, 'Mid-career professional': 40} |
| P02 | [#420](https://github.com/seokcode/agent-reliability-gate/issues/420) | ✅ |  | 같은 시드 재현성 / 다른 시드 차이 | 재현성 확인 |
| P03 | [#421](https://github.com/seokcode/agent-reliability-gate/issues/421) | ✅ |  | 시드 생략 시 임의 시드 기록 → 기록된 시드로 재현 | 시드 396682로 재현 |
| P04 | [#422](https://github.com/seokcode/agent-reliability-gate/issues/422) | ✅ |  | n=1, n=3, n=0, n=-5 | 소규모 OK, 0/-5 exit 2 |
| P05 | [#423](https://github.com/seokcode/agent-reliability-gate/issues/423) | ✅ |  | n=250: 이름·ID 유일성 | 250명 이름·ID 유일 |
| P06 | [#424](https://github.com/seokcode/agent-reliability-gate/issues/424) | ✅ |  | share 합이 1이 아닌 입력(3:2:1) | 50/33/17 |
| P07 | [#425](https://github.com/seokcode/agent-reliability-gate/issues/425) | ✅ |  | 한 세그먼트 share=0 | B 0명 |
| P08 | [#426](https://github.com/seokcode/agent-reliability-gate/issues/426) | ❌ | 낮음 | 모든 share=0 | IndexError 등 traceback: IndexError: list index out of range |
| P09 | [#427](https://github.com/seokcode/agent-reliability-gate/issues/427) | ❌ | 낮음 | 음수 share | 음수 share를 검증 없이 수용, 분포 {'A': 100} |
| P10 | [#428](https://github.com/seokcode/agent-reliability-gate/issues/428) | ❌ | 중간 | income 입력 오류: 순서 뒤집힘 / 요소 1개 / '50k' 문자열 | traceback 발생: ['50k'] ({'뒤집힘': 'ok', '1개': 'err', '50k': 'CRASH'}) |
| P11 | [#429](https://github.com/seokcode/agent-reliability-gate/issues/429) | ❌ | 낮음 | age 입력: 누락 / 뒤집힘 [38,24] / 소수 | age 뒤집힘이 traceback: ValueError: empty range in randint(38, 24) |
| P12 | [#430](https://github.com/seokcode/agent-reliability-gate/issues/430) | ✅ |  | 필수 필드 누락 / objections 빈 배열 | 4종 모두 exit 2 |
| P13 | [#431](https://github.com/seokcode/agent-reliability-gate/issues/431) | ❌ | 중간 | customer.json이 깨진 JSON | JSONDecodeError traceback: json.decoder.JSONDecodeError: Expecting property name enclosed in double quotes: line 1 column 2 (char 1) |
| P14 | [#432](https://github.com/seokcode/agent-reliability-gate/issues/432) | ✅ |  | pitch 누락 / 빈 파일 / 공백만 | 3종 모두 exit 2 |
| P15 | [#433](https://github.com/seokcode/agent-reliability-gate/issues/433) | ✅ |  | brief 생성: 치환 누락·중괄호·한글 pitch | 원문 포함, 잔존 플레이스홀더 없음 (12 briefs, 2 waves) |
| P16 | [#434](https://github.com/seokcode/agent-reliability-gate/issues/434) | ❌ | 낮음 | prompts --wave 0 | ValueError traceback: ValueError: range() arg 3 must not be zero |
| P17 | [#435](https://github.com/seokcode/agent-reliability-gate/issues/435) | ✅ |  | 답변 전 status/check/tally | 정상 |
| P18 | [#436](https://github.com/seokcode/agent-reliability-gate/issues/436) | ✅ |  | 합성 답변 100건 → check → tally: 독립 재집계와 대조 | buy 49/100 일치 (※합성 답변) |
| P19 | [#437](https://github.com/seokcode/agent-reliability-gate/issues/437) | ✅ |  | save: 설명문+코드펜스 JSON / 깨진 응답 / 없는 ID | 펜스 JSON 저장, 깨진 응답·없는 ID 거부 |
| P20 | [#438](https://github.com/seokcode/agent-reliability-gate/issues/438) | ❌ | 중간 | 이미 유효한 답이 있는 버이어에 save가 잘못된 응답을 받음 | 잘못된 재저장 한 번으로 기존의 유효한 답변 파일이 삭제됨(데이터 손실) |
| P21 | [#439](https://github.com/seokcode/agent-reliability-gate/issues/439) | ✅ |  | 답변 검증: 잘못된 id / buys 문자열 / reason_code 오류 | 4건 지적, 유효 1건만 집계 |
| P22 | [#440](https://github.com/seokcode/agent-reliability-gate/issues/440) | ❌ | 중간 | 답변 파일이 JSON null / 숫자 / 객체배열 | 비객체 JSON에서 TypeError traceback (null/5/객체배열 = [True, True, True]). 하위 에이전트가 JSON 객체 아닌 걸 쓰면 check·tally 전체가 중단 |
| P23 | [#441](https://github.com/seokcode/agent-reliability-gate/issues/441) | ❌ | 중간 | 답변에 페르소나 키(segment/income) 에코 | 답변의 키가 페르소나를 덮어씀: segment 에코 → 가짜 그룹 생성=True, income 문자열 → rc=1 CRASH(TypeError: '<' not supported between instances of 'str' and 'int') |
| P24 | [#442](https://github.com/seokcode/agent-reliability-gate/issues/442) | ❌ | 중간 | reason이 null/숫자인 답변 | reason=null에서 results.md 생성 중 traceback: AttributeError: 'NoneType' object has no attribute 'replace' |
| P25 | [#443](https://github.com/seokcode/agent-reliability-gate/issues/443) | 📝 | 중간 | 일부만 답한 패널(5/100)로 tally | 5/100만 답해도 tally 성공(exit 0). 헤드라인 '**2 buy · 3 pass** (40% buy) out of 5 simulated buyers. Seed 7, so the'. 최소 응답 수 경고 없음(누락 95건은 한 줄로만 표기) |
| P26 | [#444](https://github.com/seokcode/agent-reliability-gate/issues/444) | ✅ |  | 작은 표본의 '(thin)' 표시·소득 구간 | thin 표시 존재 |
| P27 | [#445](https://github.com/seokcode/agent-reliability-gate/issues/445) | ❌ | 높음 | 재-init(다른 pitch·시드) 시 이전 답변 잔존 | 재-init 후에도 이전 답변 100건이 '유효'로 남음(check: 'all answers present and valid' / prompts: 'every buyer has a valid answer. Next: panel.py tally'). 새 pitch로 재테스트해도 구매율이 40% → 4... |
| P28 | [#446](https://github.com/seokcode/agent-reliability-gate/issues/446) | ❌ | 중간 | '같은 시드 + --quick(n=20)'이 100명 패널과 비교 가능한가 | founder-offer SKILL이 말하는 '같은 시드로 재테스트'는 n이 다르면 카드가 달라짐(앞 20명 중 0명만 동일). 전/후 비교의 모집단이 달라져 구매율 차이를 오해할 수 있음 |

### 가격 (van_westendorp.py)

| ID | 이슈 | 판정 | 심각도 | 시나리오 | 관찰 |
| --- | --- | --- | --- | --- | --- |
| V01 | [#447](https://github.com/seokcode/agent-reliability-gate/issues/447) | ✅ |  | 알려진 분포 → PMC≤OPP≤IPP≤PME 및 교차점 정합 | PMC 2.81 ≤ OPP 4.31 ≤ IPP 4.70 ≤ PME 7.08, OPP에서 0.01≈0.01 |
| V02 | [#448](https://github.com/seokcode/agent-reliability-gate/issues/448) | ✅ |  | $6.50이 범위 안/위/아래인지 판정(--price) | below/inside/above 3종 정확 (범위 $2.76~$6.98) |
| V03 | [#449](https://github.com/seokcode/agent-reliability-gate/issues/449) | ✅ |  | CSV와 답변 폴더 입력이 같은 데이터에서 같은 결과 | 동일 |
| V04 | [#450](https://github.com/seokcode/agent-reliability-gate/issues/450) | ❌ | 중간 | 엑셀이 저장한 UTF-8 BOM CSV | BOM 때문에 첫 헤더 'too_cheap'를 못 찾아 전원 탈락: rc=2 stderr='error: need at least 5 complete answers (got 0)' |
| V05 | [#451](https://github.com/seokcode/agent-reliability-gate/issues/451) | 📝 | 낮음 | CSV 헤더 대소문자/공백/추가 열 | 추가 열은 OK(True). 헤더가 'Too Cheap' 형태면 전원 탈락 후 오류 메시지가 'error: need at least 5 complete answers (got 0)'뿐이라 원인이 헤더명임을 알려주지 않음 |
| V06 | [#452](https://github.com/seokcode/agent-reliability-gate/issues/452) | ❌ | 중간 | 통화표기: '$5.50', '1,200', 유럽식 '6,50' | '$5.50'→5.5, '1,200'→1200.0 정상. 그러나 쉼표 소수 '6,50'→650.0로 조용히 100배 오독(경고 없음) |
| V07 | [#453](https://github.com/seokcode/agent-reliability-gate/issues/453) | ✅ |  | 불완전/순서 어긋난 응답 제외·집계 | 3건 제외 보고 |
| V08 | [#454](https://github.com/seokcode/agent-reliability-gate/issues/454) | ✅ |  | 표본 4건 / 정확히 5건 | 4건 거부, 5건 허용 |
| V09 | [#455](https://github.com/seokcode/agent-reliability-gate/issues/455) | ✅ |  | 모든 응답이 동일한 값 | 처리됨: **Acceptable range: $2.01 to $6.00.** |
| V10 | [#456](https://github.com/seokcode/agent-reliability-gate/issues/456) | ❌ | 중간 | 이상치 1건(too_expensive=5000)이 해상도를 무너뜨리는가 | 이상치 1건으로 격자 간격이 0.01→약 $12.5로 커져 OPP가 $4.33→$7.61로 이동, PMC 2.93→7.28. 설문 이상치 처리/윈저라이징 없음 |
| V11 | [#457](https://github.com/seokcode/agent-reliability-gate/issues/457) | 📝 | 낮음 | 아주 낮은 가격(0.01~0.05) | 격자 간격 하한이 0.01이라 0.01~0.05 범위에서는 점추정 해상도가 5단계뿐(OPP=0.02). 단가가 센트 단위인 상품(광고 CPM, 마이크로 결제)에는 부정확 |
| V12 | [#458](https://github.com/seokcode/agent-reliability-gate/issues/458) | ✅ |  | 원화 단위 큰 가격(3,000~12,000) | OPP ₩4773 (통화 기호는 $ 고정 출력) |
| V13 | [#459](https://github.com/seokcode/agent-reliability-gate/issues/459) | ✅ |  | 입력 경로 오류: 빈 폴더 / 없는 CSV / 지원 안 하는 확장자 | 3종 exit 2 |
| V14 | [#460](https://github.com/seokcode/agent-reliability-gate/issues/460) | ❌ | 낮음 | 답변 폴더에 객체가 아닌 JSON(배열/null) | AttributeError traceback(AttributeError: 'list' object has no attribute 'get'). panel.py는 같은 입력을 '무효'로 처리하는데 이쪽은 비일관 |
| V15 | [#461](https://github.com/seokcode/agent-reliability-gate/issues/461) | ✅ |  | --json 출력이 엄격 JSON인가(교차점 없음 포함) | 파싱 성공 dropped=0 |
| V16 | [#462](https://github.com/seokcode/agent-reliability-gate/issues/462) | 📝 | 낮음 | 양극화된 응답(절반은 0.5에서 too_cheap, 나머지는 5에서 cheap) | PMC=OPP=$0.82(=거의 0원), IPP=$5.02, 범위 $0.82~$6.00를 경고 없이 '정상 범위'로 보고. 응답이 한 점에 몰리면 점들이 퇴화하지만 품질 경고 장치 없음 |
| V17 | [#463](https://github.com/seokcode/agent-reliability-gate/issues/463) | ❌ | 낮음 | 짝수 표본의 중앙값 | 표준 중앙값 35인데 40 반환(상위 중앙값). 보고서의 'Median answers'가 짝수 n에서 치우침 |

### 플랜 판정 (compile.py)

| ID | 이슈 | 판정 | 심각도 | 시나리오 | 관찰 |
| --- | --- | --- | --- | --- | --- |
| L01 | [#464](https://github.com/seokcode/agent-reliability-gate/issues/464) | ✅ |  | README 예시(숫자 + 구매율 40%) → Profitable | Profitable ✓×4 |
| L02 | [#465](https://github.com/seokcode/agent-reliability-gate/issues/465) | ✅ |  | numbers.json 없음 → Incomplete | Incomplete + 안내 |
| L03 | [#466](https://github.com/seokcode/agent-reliability-gate/issues/466) | ❌ | 높음 | 숫자만 있고 패널 결과 없음 | 패널을 한 번도 돌리지 않았는데 'Verdict: Profitable'(exit 0) 판정. README는 'enough of the panel buys'를 조건으로 명시하나 패널 부재는 조용히 건너뜀 → 가장 위험한 오판 |
| L04 | [#467](https://github.com/seokcode/agent-reliability-gate/issues/467) | ✅ |  | 구매율 20% < 25% 기준 / --min-buy-rate 0.15 완화 | 기준 변경에 따라 전환 |
| L05 | [#468](https://github.com/seokcode/agent-reliability-gate/issues/468) | ❌ | 높음 | 패널 3명만 답하고 전원 구매(3/3=100%) | 3명 응답(100명 중)만으로 구매율 100% → Profitable. 최소 응답 수 검증 없음 |
| L06 | [#469](https://github.com/seokcode/agent-reliability-gate/issues/469) | ✅ |  | 건당 손실 + 연 손실 | Not yet ✗×2 |
| L07 | [#470](https://github.com/seokcode/agent-reliability-gate/issues/470) | ✅ |  | break-even이 capacity 초과 / 영원히 도달 불가 | 두 경우 모두 ✗ |
| L08 | [#471](https://github.com/seokcode/agent-reliability-gate/issues/471) | 📝 | 중간 | 연 영업이익은 흑자지만 시작비 미회수·필요현금 막대 | 판정=Profitable. 시작비 $900,000을 1년 내 회수 못하고(payback=None) 필요현금 $900,000인데도 검사 항목에 회수기간·현금이 없어 'Profitable'. README에 '영업이익' 기준이라고 적혀 있으나 라벨은 사업 전체 수익성처럼 읽힘 |
| L09 | [#472](https://github.com/seokcode/agent-reliability-gate/issues/472) | ❌ | 중간 | 깨진 numbers.json / 필수키 누락 results.json | 깨진 numbers.json=CRASH(json.decoder.JSONDecodeError: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)) / results.json 키 누락=CRASH(KeyError: 'b... |
| L10 | [#473](https://github.com/seokcode/agent-reliability-gate/issues/473) | ❌ | 중간 | 서로 다른 사업의 numbers.json과 panel results.json | 다른 사업의 패널 결과(SaaS B)와 카페 숫자를 합쳐 'Verdict: Profitable' 판정. business 필드 대조 없음 → 이전 실험의 results.json이 남아 있으면 오판 |
| L11 | [#474](https://github.com/seokcode/agent-reliability-gate/issues/474) | ✅ |  | 플랜 조립: 제목·섹션·누락 목록·헤딩 강등 | 구성 정상 |
| L12 | [#475](https://github.com/seokcode/agent-reliability-gate/issues/475) | ✅ |  | founder/ 폴더 없음 | 안내 정상 |

### End-to-end 파이프라인(합성 구매자)

| ID | 이슈 | 판정 | 심각도 | 시나리오 | 관찰 |
| --- | --- | --- | --- | --- | --- |
| E01 | [#476](https://github.com/seokcode/agent-reliability-gate/issues/476) | ✅ |  | 말차 카페(토론토) 기준선 | Verdict: Profitable / 구매 48/100 (48%) / Acceptable range: $3.32 to $8.81. / Your current price, $6.50, is inside the acceptable range. / CFO 손익분기 Break-even: 186 cups ... |
| E02 | [#477](https://github.com/seokcode/agent-reliability-gate/issues/477) | 📝 | 낮음 | B2B SaaS 구독 | Verdict: Profitable / 구매 34/100 (34%) / Acceptable range: $29.38 to $72.22. / Your current price, $49.00, is inside the acceptable range. / CFO 손익분기 Break-even: 280 cl... |
| E03 | [#478](https://github.com/seokcode/agent-reliability-gate/issues/478) | ✅ |  | 드롭쉬핑 스토어(얇은 마진) | Verdict: Not yet / 구매 38/100 (38%) / Acceptable range: $17.91 to $47.00. / Your current price, $40.00, is inside the acceptable range. / CFO 손익분기 Break-even: 10 orders... |
| E04 | [#479](https://github.com/seokcode/agent-reliability-gate/issues/479) | 📝 | 낮음 | 한국 동네 분식집(원화) | Verdict: Profitable / 구매 62/100 (62%) / Acceptable range: $3612.29 to $9178.76. / Your current price, $6500.00, is inside the acceptable range. / CFO 손익분기 Break-even: ... |
| E05 | [#480](https://github.com/seokcode/agent-reliability-gate/issues/480) | ✅ |  | 구독 박스(낮은 수요) | Verdict: Not yet / 구매 9/100 (9%) / Acceptable range: $9.87 to $25.30. / Your current price, $35.00, is above the acceptable range. / CFO 손익분기 Break-even: 15 boxs a day. |
| E06 | [#481](https://github.com/seokcode/agent-reliability-gate/issues/481) | ✅ |  | 프리랜스 에이전시(용량 제약) | Verdict: Profitable / 구매 50/100 (50%) / Acceptable range: $2093.34 to $5413.44. / Your current price, $4000.00, is inside the acceptable range. / CFO 손익분기 Break-even: ... |
| E07 | [#482](https://github.com/seokcode/agent-reliability-gate/issues/482) | ✅ |  | 피트니스 스튜디오(시작비 큼) | Verdict: Profitable / 구매 56/100 (56%) / Acceptable range: $16.04 to $40.34. / Your current price, $28.00, is inside the acceptable range. / CFO 손익분기 Break-even: 51 cla... |
| E08 | [#483](https://github.com/seokcode/agent-reliability-gate/issues/483) | ✅ |  | 초기 아이디어 --quick(n=20) | Verdict: Profitable / 구매 9/20 (45%) / Acceptable range: $2.41 to $6.49. / Your current price, $5.00, is inside the acceptable range. / CFO 손익분기 Break-even: 50 cups a day. |

### 정적 검토(SKILL.md·저장소)

| ID | 이슈 | 판정 | 심각도 | 시나리오 | 관찰 |
| --- | --- | --- | --- | --- | --- |
| S01 | [#484](https://github.com/seokcode/agent-reliability-gate/issues/484) | ✅ |  | Python 3.8 문법 호환 + 네트워크 import 없음 | 4개 도구 3.8 문법 OK, 네트워크 import 없음(표준 라이브러리만) |
| S02 | [#485](https://github.com/seokcode/agent-reliability-gate/issues/485) | 📝 | 낮음 | 저장소 자체 테스트 스위트 실행 + 이번에 찾은 결함에 대한 커버리지 | 29개 테스트 통과(OK). 정상 경로 중심이며 오류 입력·재초기화·부분 패널·비객체 JSON 등 본 평가의 결함군을 다루는 테스트는 없음 |
| S03 | [#486](https://github.com/seokcode/agent-reliability-gate/issues/486) | 📝 | 낮음 | SKILL.md ↔ 도구 인터페이스 일치(플래그·경로) | 경로/도구명 일치(True). 단 SKILL의 `--quick`/`--n 100/--quick`은 panel.py에 없는 플래그(에이전트가 --n 20으로 번역해야 함) |
| S04 | [#487](https://github.com/seokcode/agent-reliability-gate/issues/487) | ✅ |  | 플랜 조립이 기대하는 산출물 파일을 각 SKILL이 실제로 쓰는가 | 10개 섹션 모두 담당 SKILL에 명시 |
| S05 | [#488](https://github.com/seokcode/agent-reliability-gate/issues/488) | ✅ |  | 보드 렌즈의 인물 귀속 규칙(인용 금지) 준수 | 직접 인용 없음, 면책 문구 존재 |
| S06 | [#489](https://github.com/seokcode/agent-reliability-gate/issues/489) | ✅ |  | 패널 brief의 sycophancy 완화 장치와 출력 스키마 | 비동조 지시 + 스키마 완비. 다만 한계: 지시문만으로 LLM의 호의 편향을 보장 못 하며 README도 구매율을 상한으로 보라고 명시 |
| S07 | [#490](https://github.com/seokcode/agent-reliability-gate/issues/490) | 📝 | 낮음 | 비용 추정: 100명 패널 1회 실행 규모 | brief 평균 2270자(≈649토큰 입력) × 100명 = 서브에이전트 호출 100회. 호출당 파일 쓰기 1회(기본 권한 모드면 승인 100번). SKILL이 --quick(20명)·accept-edits 모드를 권고하는 것은 적절. offer 재테스트·board·marketing까지 포함하면 ... |

### 실제 LLM 서브에이전트 10명

| ID | 이슈 | 판정 | 심각도 | 시나리오 | 관찰 |
| --- | --- | --- | --- | --- | --- |
| R01 | [#491](https://github.com/seokcode/agent-reliability-gate/issues/491) | ✅ |  | 실제 서브에이전트 10명: 답변 JSON 형식 준수 | haiku 서브에이전트 10명이 brief만 읽고 답변 파일을 직접 작성. panel.py check = 'all answers present and valid', 추가 키·코드펜스 없음. reason_code는 9개 중 4종 사용(other 1건: '새 걸 시도해봄'에 맞는 코드가 없어서) |
| R02 | [#492](https://github.com/seokcode/agent-reliability-gate/issues/492) | ❌ | 높음 | 실제 패널 10명: 오픈 특가가 구매 의사를 지배 | 예시 pitch(오픈 주간 $4.95 + 정가 $6.50)로 10명 실행: 6 buy · 4 pass(60%). 그러나 buy 6명 중 5명이 '$4.95 오픈 특가라서 한두 번 시도'(P003/P004/P005/P008/P009)이고 1명은 '한 번만 시도'(P002). 첫 달 구매횟수는 최대 2... |
| R03 | [#493](https://github.com/seokcode/agent-reliability-gate/issues/493) | 📝 | 중간 | 실제 패널 10명: 토큰·시간 비용 실측 | 서브에이전트 1명당 74.8k~75.4k 토큰(haiku, 에이전트 기본 컨텍스트 포함), 약 9~12초(10명 병렬). brief 자체는 ≈650토큰인데 호출당 고정 오버헤드가 지배적. 100명 ≈ 7.5M 토큰, 10 wave. SKILL이 경고한 '100회 호출·파일 쓰기 승인 100번' 외에... |
| R04 | [#494](https://github.com/seokcode/agent-reliability-gate/issues/494) | 📝 | 낮음 | 실제 패널 10명: 가격 범위 vs 예시 가격 | 10명의 4개 가격 답변으로 van_westendorp.py: 범위 $3.01~$6.00, PMC=OPP=$3.01, IPP=$4.96. 예시의 정가 $6.50이 '범위 위'로 판정됨(README는 같은 예시의 가격 검증을 시연하지 않음). 답변의 가격 값이 $0.50 단위로 군집해 곡선이 계단형이... |
