import json
import os
import sys
from collections import Counter

H = os.path.dirname(os.path.abspath(__file__))
res = json.load(open(os.path.join(H, "results.json"), encoding="utf-8"))

# 실제 LLM 서브에이전트 10명 실행(harness 밖에서 수행, 결과는 realpanel/ 에 저장)
res += [
    {"id": "R01", "category": "Real-LLM", "title": "실제 서브에이전트 10명: 답변 JSON 형식 준수", "expected": "10/10 유효한 답변, 스키마 이탈 없음",
     "status": "PASS", "severity": "", "observed": "haiku 서브에이전트 10명이 brief만 읽고 답변 파일을 직접 작성. panel.py check = 'all answers present and valid', 추가 키·코드펜스 없음. reason_code는 9개 중 4종 사용(other 1건: '새 걸 시도해봄'에 맞는 코드가 없어서)", "secs": 0},
    {"id": "R02", "category": "Real-LLM", "title": "실제 패널 10명: 오픈 특가가 구매 의사를 지배", "expected": "buys=true가 정가 기준의 지속 구매를 의미해야 함",
     "status": "ISSUE", "severity": "high", "observed": "예시 pitch(오픈 주간 $4.95 + 정가 $6.50)로 10명 실행: 6 buy · 4 pass(60%). 그러나 buy 6명 중 5명이 '$4.95 오픈 특가라서 한두 번 시도'(P003/P004/P005/P008/P009)이고 1명은 '한 번만 시도'(P002). "
     "첫 달 구매횟수는 최대 2회(평균 1.8회)이며 정가에서 주 4회 이상 사는 사람은 0명. 그런데 buys 불리언은 '특가 체험'과 '정가 정착'을 구분하지 않아 compile.py 기준(25%)을 60%로 통과하고, 같은 예시의 CFO 입력은 하루 383잔(≈ 정착 고객 다수)을 가정함",
     "secs": 0},
    {"id": "R03", "category": "Real-LLM", "title": "실제 패널 10명: 토큰·시간 비용 실측", "expected": "100명 패널 비용을 사전에 예측 가능",
     "status": "NOTE", "severity": "med", "observed": "서브에이전트 1명당 74.8k~75.4k 토큰(haiku, 에이전트 기본 컨텍스트 포함), 약 9~12초(10명 병렬). brief 자체는 ≈650토큰인데 호출당 고정 오버헤드가 지배적. 100명 ≈ 7.5M 토큰, 10 wave. SKILL이 경고한 '100회 호출·파일 쓰기 승인 100번' 외에 토큰 규모는 문서에 없음", "secs": 0},
    {"id": "R04", "category": "Real-LLM", "title": "실제 패널 10명: 가격 범위 vs 예시 가격", "expected": "소표본에서도 해석 가능한 범위",
     "status": "NOTE", "severity": "low", "observed": "10명의 4개 가격 답변으로 van_westendorp.py: 범위 $3.01~$6.00, PMC=OPP=$3.01, IPP=$4.96. 예시의 정가 $6.50이 '범위 위'로 판정됨(README는 같은 예시의 가격 검증을 시연하지 않음). 답변의 가격 값이 $0.50 단위로 군집해 곡선이 계단형이고 소표본에서 점추정이 퇴화함", "secs": 0},
]

FIX = {
    "C03": "문서에 '구독/반복매출은 단위=활성고객·days_per_month=1로 근사, 이탈 미모델링'을 명시하거나 churn 필드(선택)를 추가.",
    "C06": "capacity 비교 전에 breakeven이 inf이면 '손익분기 도달 불가'로 별도 문구 출력.",
    "C10": "analyse() 전체의 float 변환을 try/except로 감싸 NumbersError('price is not a number: ...')로 변환.",
    "C11": "ramp_per_day 요소 float 변환 실패를 NumbersError로 변환(길이 검증 옆에 함께).",
    "C13": "days_per_month <= 0이면 NumbersError.",
    "C14": "variable/fixed/startup cost, plan/ramp는 음수 금지(또는 경고). 리베이트는 별도 필드.",
    "C19": "--json에서 inf/-inf/nan을 None으로 치환(breakeven_per_day처럼 margin_at_plan도).",
    "C22": "입력에 선택 필드 `currency`(기호/코드)를 추가하고 _money/_whole에서 사용.",
    "C23": "선택 필드 `unit_plural` 추가, 없으면 'units' 대신 '<unit>(s)'처럼 중립 표기.",
    "C24": "ceil 전에 round(x, 9)로 부동소수점 오차 제거.",
    "P08": "모든 share가 0이면 균등 배분하거나 PanelError.",
    "P09": "share < 0이면 PanelError.",
    "P10": "validate_customer에서 income 값을 float 변환 시도 후 PanelError로 보고.",
    "P11": "age가 [lo, hi]이고 lo<=hi인지 검증, 아니면 PanelError.",
    "P13": "init에서 customer.json의 JSONDecodeError도 PanelError('customer.json is not valid JSON')로 변환.",
    "P16": "--wave는 1 이상 검증.",
    "P20": "save는 임시 파일에 쓰고 검증 통과 시에만 os.replace, 실패 시 기존 파일 유지.",
    "P22": "_answer_ok 첫 줄에서 isinstance(a, dict) 확인.",
    "P23": "tally에서 답변 키 중 ANSWER 스키마 필드만 병합(페르소나 키 덮어쓰기 금지). income은 항상 페르소나 값 사용.",
    "P24": "results_md에서 str(q)로 강제 변환하거나 _answer_ok에서 reason이 문자열인지 검증.",
    "P25": "tally 헤드라인에 '답변 N/100'을 강조하고 answered < 0.8*dealt이면 경고, results.json에 coverage 필드 추가(compile.py가 이를 사용).",
    "P27": "init 시 기존 panel/answers·briefs가 있으면 --force 없이는 거부하거나 삭제. 더 안전하게는 panel.json의 pitch 해시를 답변 파일에 기록·대조.",
    "P28": "founder-offer SKILL에서 '같은 시드·같은 n'으로 재테스트하도록 수정하거나, deal이 n과 무관하게 앞 k명이 동일하도록(prefix-stable) 변경.",
    "V04": "csv를 encoding='utf-8-sig'로 열기.",
    "V05": "헤더를 소문자·공백→밑줄로 정규화하고, 필수 열이 없으면 '열 이름이 too_cheap,cheap,expensive,too_expensive 여야 함'을 오류로 안내.",
    "V06": "쉼표 소수 형식을 감지(마지막 구분자가 쉼표이고 뒤 숫자 1~2자리)하거나 --decimal-comma 옵션/경고 추가.",
    "V10": "격자 상·하한을 5/95 백분위로 제한하거나 로그 격자 사용, 이상치 제외 건수 보고.",
    "V11": "step 하한 0.01 대신 (hi-lo)/400을 그대로 사용하되 최소 1e-6.",
    "V14": "read()에서 dict가 아니면 raw.append(None).",
    "V16": "네 점이 한 지점(예: PMC==OPP)에 겹치거나 범위가 가격 중앙값의 N배 초과이면 '응답 품질 의심' 경고.",
    "V17": "statistics.median 사용.",
    "L03": "패널 결과가 없으면 verdict를 'Unvalidated demand'(또는 Not yet)로 하고 Profitable을 금지; 또는 체크 4를 필수로.",
    "L05": "results.json의 answered/dealt 비율을 검사(예: <80%면 ✗)하고 최소 응답 수(예: 20) 요구.",
    "L08": "체크에 '시작비 회수월 <= 12(또는 임계)'와 '필요현금'을 포함하거나 라벨을 'Operating profit positive'로 변경.",
    "L09": "json.loads/KeyError를 잡아 'numbers.json is not valid JSON'처럼 오류 처리.",
    "L10": "panel results.json의 business와 numbers.json의 business를 대조해 불일치면 ✗/경고.",
    "S02": "이번 시나리오 중 ISSUE 항목(재-init, 비객체 JSON, 부분 패널, 오류 입력)을 회귀 테스트로 추가.",
    "S03": "SKILL의 `--quick`을 '--n 20'으로 정정하거나 panel.py에 --quick 별칭 추가.",
    "S07": "SKILL.md에 토큰 규모(≈75k/buyer 실측)와 --quick 기본 권장을 명시.",
    "E02": "C03과 동일: 구독 모델링 한계 명시.",
    "E04": "C22와 동일: currency 필드, 단위 복수형(C23: '63 인분s').",
    "R02": "brief의 buys를 정가 기준으로 정의하거나 두 필드로 분리('buys_at_regular_price', 'would_try_at_promo'). pitch 예시에서 프로모를 분리하고 compile.py는 정가 기준 구매율만 사용.",
    "R03": "SKILL.md에 실측 토큰 규모를 표기하고, 한 에이전트가 여러 buyer brief를 처리하는 '배치 모드' 옵션(독립성 trade-off 명시)을 제공.",
    "R04": "소표본(n<30)에서는 범위 대신 경고를 출력하고 응답 값 군집(반올림)을 안내.",
}

SEV = {"high": "높음", "med": "중간", "low": "낮음", "": "-"}
cnt = Counter(r["status"] for r in res)
sevc = Counter((r["status"], r["severity"]) for r in res if r["status"] != "PASS")
cats = {}
for r in res:
    cats.setdefault(r["category"], Counter())[r["status"]] += 1

json.dump({"results": res, "fix": FIX}, open(os.path.join(H, "final.json"), "w"), ensure_ascii=False, indent=1)
print(cnt, sevc)
for k, v in cats.items():
    print(k, dict(v))
