from lib import *

UE = load_mod(CFO, "ue_under_test")
CAT = "CFO"


def _ok(cond, good, bad, sev="med"):
    return ("PASS", good, "") if cond else ("ISSUE", bad, sev)


@scenario("C01", CAT, "README 예시(말차 카페) 숫자 재현", "README의 $4.76 / 186잔 / 38% / $93,926 / 8개월 / $34,092 일치")
def c01(wd):
    rc, j, err = cfo_json(wd, rjson(CFO_EX))
    rc2, out, _ = run(CFO, [CFO_EX, "--out", os.path.join(wd, "cfo.md")], wd)
    md = open(os.path.join(wd, "cfo.md"), encoding="utf-8").read()
    got = (round(j["contribution"], 2), -(-j["breakeven_per_day"] // 1), round(j["margin_at_plan"] * 100),
           round(j["year1_profit"]), j["payback_month"], round(j["cash_needed"]))
    want = (4.76, 186, 38, 93926, 8, 34092)
    return _ok(got == want and "## Year 1, month by month" in md and rc2 == 0,
               "일치 %s, --out 보고서 생성" % (got,), "불일치 got=%s want=%s" % (got, want), "high")


@scenario("C02", CAT, "고정 판매량(ramp 없음) 카페: 독립 계산과 대조", "수기 계산과 동일")
def c02(wd):
    s = spec(price=5.0, variable=[{"cost": 1.5}, {"cost": 0.5}], fixed_monthly=[{"cost": 6000}],
             startup=[{"cost": 12000}], plan_per_day=120)
    rc, j, _ = cfo_json(wd, s)
    contrib = 3.0
    be = 6000 / (contrib * 30)
    margin = (contrib - 6000 / (120 * 30)) / 5.0
    y1 = (120 * 30 * 3.0 - 6000) * 12
    ok = abs(j["breakeven_per_day"] - be) < 1e-9 and abs(j["margin_at_plan"] - margin) < 1e-9 and abs(j["year1_profit"] - y1) < 1e-6
    return _ok(ok, "break-even %.2f, margin %.1f%%, Y1 $%d 일치" % (be, margin * 100, y1), "수기 계산과 불일치")


@scenario("C03", CAT, "SaaS(client-month, 이탈 없음) 모델링", "입력 가능하나 이탈/반복매출 개념은 없음")
def c03(wd):
    s = spec(unit="client-month", price=49, variable=[{"cost": 6}], fixed_monthly=[{"cost": 12000}],
             startup=[{"cost": 20000}], days_per_month=1, plan_per_day=400,
             ramp_per_day=[20, 60, 110, 160, 210, 250, 290, 320, 350, 370, 385, 400])
    rc, j, _ = cfo_json(wd, s)
    return ("NOTE", "계산은 됨(Y1 $%d, 손익분기 %.0f). 단 '일당 판매량'을 월 활성 고객수로 우회해야 하고 이탈(churn)·누적 구독 개념이 없어 "
            "고객이 매달 새로 팔리는 것처럼 계산됨" % (j["year1_profit"], j["breakeven_per_day"]), "low")


@scenario("C04", CAT, "드롭쉬핑(마진 얇음)", "낮은 마진을 정확히 보고하고 What-if에서 손실 전환 표시")
def c04(wd):
    s = spec(unit="order", price=40, variable=[{"cost": 24}, {"cost": 6}, {"cost": 1.46}], fixed_monthly=[{"cost": 2500}],
             startup=[{"cost": 3000}], plan_per_day=12)
    rc, out, err = cfo_run(wd, s)
    return _ok(rc == 0 and "Unit costs +15%" in out, "정상 보고. 얇은 마진 시나리오 표 포함", "보고 실패 " + fmt_rc(rc, out, err))


@scenario("C05", CAT, "B2B 컨설팅(월 22영업일, 소량 고단가)", "정상 계산")
def c05(wd):
    s = spec(unit="project", price=4000, variable=[{"cost": 1800}], fixed_monthly=[{"cost": 9000}],
             startup=[{"cost": 5000}], days_per_month=22, plan_per_day=0.5, capacity_per_day=1)
    rc, j, _ = cfo_json(wd, s)
    return _ok(j and abs(j["breakeven_per_day"] - 9000 / (2200 * 22)) < 1e-9, "break-even %.3f/일 (소수 판매량 허용)" % j["breakeven_per_day"], "계산 오류")


@scenario("C06", CAT, "가격 < 변동비(건당 손실)", "경고 + 손익분기 'never'. capacity 있을 때 메시지가 깨지지 않아야 함")
def c06(wd):
    s = spec(price=3.0, variable=[{"cost": 4.0}], capacity_per_day=100)
    rc, out, err = cfo_run(wd, s)
    bad = "inf" in out.lower().replace("information", "")
    return _ok(rc == 0 and not bad, "경고·never 정상", "보고서에 'inf' 문자열 노출: " + [l for l in out.splitlines() if "inf" in l.lower()][:1].__str__(), "low")


@scenario("C07", CAT, "공헌이익 정확히 0", "손익분기 never로 처리", )
def c07(wd):
    rc, j, err = cfo_json(wd, spec(price=4.0, variable=[{"cost": 4.0}]))
    return _ok(rc == 0 and j["breakeven_per_day"] is None, "breakeven=null(never)", "처리 이상 " + str(j and j["breakeven_per_day"]))


@scenario("C08", CAT, "고정비 0", "손익분기 0, 즉시 이익")
def c08(wd):
    rc, j, _ = cfo_json(wd, spec(fixed_monthly=[], startup=[]))
    return _ok(rc == 0 and j["breakeven_per_day"] == 0 and j["payback_month"] == 1, "break-even 0, 회수 1개월", "이상: " + str(j and (j["breakeven_per_day"], j["payback_month"])))


@scenario("C09", CAT, "price 누락 / 0 / 음수", "traceback 없이 exit 2 + 사람이 읽는 메시지")
def c09(wd):
    res = []
    bad = False
    for label, mut in (("누락", lambda s: s.pop("price")), ("0", lambda s: s.update(price=0)), ("-5", lambda s: s.update(price=-5))):
        s = spec()
        mut(s)
        rc, out, err = cfo_run(wd, s)
        res.append("%s:rc=%s" % (label, rc))
        bad |= (rc != 2 or crashed(err))
    return _ok(not bad, "모두 exit 2 (" + ", ".join(res) + ")", "비정상: " + ", ".join(res))


@scenario("C10", CAT, "price를 문자열 통화표기 \"$6.50\"로 입력", "깨끗한 오류 메시지(사용자가 흔히 하는 실수)")
def c10(wd):
    rc, out, err = cfo_run(wd, spec(price="$6.50"))
    return _ok(rc == 2 and not crashed(err), "깨끗한 오류", "traceback으로 종료: " + fmt_rc(rc, out, err), "med")


@scenario("C11", CAT, "ramp_per_day 11개 / 비숫자 포함", "둘 다 깨끗한 오류")
def c11(wd):
    a = cfo_run(wd, spec(ramp_per_day=[1] * 11))
    b = cfo_run(wd, spec(ramp_per_day=[1] * 11 + ["abc"]))
    ok_a = a[0] == 2 and not crashed(a[2])
    ok_b = b[0] == 2 and not crashed(b[2])
    return _ok(ok_a and ok_b, "11개: 정상 오류, 비숫자: 정상 오류",
               "11개 길이 오류=%s / 비숫자 입력=%s" % ("정상" if ok_a else "crash", "정상" if ok_b else "crash(%s)" % last_line(b[2])), "med")


@scenario("C12", CAT, "variable 항목에 cost 누락 / 'free'", "깨끗한 오류")
def c12(wd):
    a = cfo_run(wd, spec(variable=[{"label": "x"}]))
    b = cfo_run(wd, spec(variable=[{"label": "x", "cost": "free"}]))
    return _ok(a[0] == 2 and b[0] == 2 and not crashed(a[2] + b[2]), "둘 다 exit 2 + 메시지", "비정상 a=%s b=%s" % (fmt_rc(*a), fmt_rc(*b)))


@scenario("C13", CAT, "days_per_month = 0", "깨끗한 오류 또는 안전한 처리")
def c13(wd):
    rc, out, err = cfo_run(wd, spec(days_per_month=0))
    return _ok(not crashed(err), "안전 처리 " + fmt_rc(rc, out, err, 100), "ZeroDivisionError traceback: " + last_line(err), "low")


@scenario("C14", CAT, "음수 비용(리베이트 등)·음수 판매량 입력", "입력 검증 또는 경고")
def c14(wd):
    rc, j, _ = cfo_json(wd, spec(variable=[{"cost": -2.0}], plan_per_day=-10))
    return _ok(False, "", "음수 변동비·음수 판매량을 그대로 받아 계산(rc=%s, 공헌이익 %.2f, Y1 %.0f). 경고 없음" % (rc, j["contribution"], j["year1_profit"]), "low") if rc == 0 else ("PASS", "거부됨", "")


@scenario("C15", CAT, "capacity가 plan·break-even보다 작음", "두 경고 모두 출력")
def c15(wd):
    rc, out, err = cfo_run(wd, spec(capacity_per_day=20, plan_per_day=50, fixed_monthly=[{"cost": 6000}]))
    return _ok("above capacity" in out and "Break-even needs" in out, "capacity 경고 2종 출력", "경고 누락")


@scenario("C16", CAT, "ramp만 있고 plan_per_day 없음", "plan = ramp 마지막 값")
def c16(wd):
    s = spec(ramp_per_day=[10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120])
    s.pop("plan_per_day")
    rc, j, err = cfo_json(wd, s)
    return _ok(rc == 0 and j["plan_per_day"] == 120, "plan=120(마지막 달)", "처리 이상 " + fmt_rc(rc, "", err))


@scenario("C17", CAT, "--price what-if = 파일 수정과 동일", "숫자 일치")
def c17(wd):
    s = spec()
    _, a, _ = cfo_json(wd, s, "--price", "12")
    s2 = dict(s, price=12)
    _, b, _ = cfo_json(wd, s2)
    return _ok(a == b, "동일 결과", "불일치")


@scenario("C18", CAT, "--volume 0.8 vs 보고서 'Volume -20%' 행", "동일 Y1 이익")
def c18(wd):
    s = spec(ramp_per_day=[10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120])
    _, a, _ = cfo_json(wd, s, "--volume", "0.8")
    sens = UE.sensitivity(s)
    row = [r for n, r in sens if n == "Volume -20%"][0]
    return _ok(abs(a["year1_profit"] - row["year1_profit"]) < 1e-6, "Y1 이익 일치 ($%.0f)" % a["year1_profit"], "불일치 %.0f vs %.0f" % (a["year1_profit"], row["year1_profit"]))


@scenario("C19", CAT, "--json이 엄격한 JSON인가(판매량 0, 손실 구조)", "Infinity/NaN 없이 파싱 가능")
def c19(wd):
    rc, out, err = cfo_run(wd, spec(plan_per_day=0, ramp_per_day=[0] * 12), "--json")
    try:
        json.loads(out, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
        return ("PASS", "엄격 파싱 성공", "")
    except ValueError as e:
        return ("ISSUE", "--json 출력에 비표준 토큰 '%s' 포함: 엄격한 JSON 파서(jq 등)는 거부" % e, "low")


@scenario("C20", CAT, "시작비 0 + 첫 달 흑자", "회수 1개월, 필요현금 $0 (부호 -0 아님)")
def c20(wd):
    rc, out, err = cfo_run(wd, spec(startup=[], fixed_monthly=[{"cost": 100}]))
    return _ok("Cash you need before it pays for itself: **$0**" in out and "-$0" not in out, "$0 정상 표기", "표기 이상")


@scenario("C21", CAT, "영업이익은 흑자지만 시작비를 1년 내 회수 못함", "경고 표시 + 'not within year 1'")
def c21(wd):
    rc, out, err = cfo_run(wd, spec(startup=[{"cost": 500000}]))
    return _ok("not earned back within year 1" in out, "회수 불가 경고 출력", "경고 누락")


@scenario("C22", CAT, "한국 분식집(원화 6,500원, 단위 '인분')", "통화 중립이어야 함", )
def c22(wd):
    s = spec(business="동네 분식집", unit="인분", price=6500, variable=[{"label": "재료", "cost": 2400}, {"label": "카드수수료", "cost": 130}],
             fixed_monthly=[{"label": "임대", "cost": 3000000}, {"label": "인건비", "cost": 4500000}], startup=[{"label": "보증금", "cost": 20000000}],
             plan_per_day=180, capacity_per_day=300)
    rc, out, err = cfo_run(wd, s)
    return ("ISSUE", "계산·UTF-8 한글은 정상(rc=%s). 그러나 통화가 '$'로 하드코딩되어 보고서가 '$6,500.00', '$7,500,000'로 출력됨. "
            "원화/엔화/유로 사용자는 해석을 오도할 수 있음" % rc, "low") if "$6,500.00" in out else ("PASS", "통화 중립", "")


@scenario("C23", CAT, "단위 영어 복수형 (box, client-month)", "문장이 자연스러워야 함")
def c23(wd):
    rc, out, err = cfo_run(wd, spec(unit="box"))
    line = [l for l in out.splitlines() if "Break-even:" in l][0]
    return ("NOTE", "복수형을 단순 's' 붙임: '%s'. 사소하지만 box/batch/class 등에서 어색" % line.strip()[:90], "low") if "boxs" in out else ("PASS", "자연스러움", "")


@scenario("C24", CAT, "손익분기가 정확히 정수일 때 부동소수점 올림 오차", "10잔이면 10으로 표기")
def c24(wd):
    s = spec(price=10.0, variable=[{"cost": 0.1}, {"cost": 0.2}, {"cost": 6.7}], fixed_monthly=[{"cost": 900}])
    a = UE.analyse(s)
    shown = math.ceil(a["breakeven_per_day"])
    return _ok(shown == 10, "10으로 표기", "정확히 10.0이어야 할 손익분기가 %.15f로 계산되어 %d로 표기(+1 오차). 실제 구조: 공헌이익 %.15f" % (a["breakeven_per_day"], shown, a["contribution"]), "low")


@scenario("C25", CAT, "잘못된 입력 파일: 없음 / 깨진 JSON / 최상위가 배열", "모두 깨끗한 오류")
def c25(wd):
    miss = run(CFO, [os.path.join(wd, "nope.json")], wd)
    bad = cfo_run(wd, "{not json")
    arr = cfo_run(wd, "[1,2,3]")
    ok = miss[0] == 2 and bad[0] == 2 and arr[0] == 2 and not crashed(miss[2] + bad[2] + arr[2])
    return _ok(ok, "3종 모두 exit 2", "없음=%s 깨짐=%s 배열=%s" % ("ok" if miss[0] == 2 else "bad", "ok" if bad[0] == 2 else "bad",
                                                         "ok" if arr[0] == 2 and not crashed(arr[2]) else "CRASH(%s)" % last_line(arr[2])), "low")


@scenario("C26", CAT, "민감도 표: 가격 -10%로 공헌이익이 음수가 되는 경우", "'never' 표기, 크래시 없음")
def c26(wd):
    rc, out, err = cfo_run(wd, spec(price=4.2, variable=[{"cost": 4.0}]))
    return _ok(rc == 0 and "| Price -10% |" in out and "never" in out, "never 표기 정상", "이상 " + fmt_rc(rc, out, err, 100))


@scenario("C27", CAT, "초대형 수치(1e12) 포맷", "천단위 콤마, 오버플로 없음")
def c27(wd):
    rc, out, err = cfo_run(wd, spec(price=1e6, variable=[{"cost": 4e5}], fixed_monthly=[{"cost": 1e12}], startup=[{"cost": 1e13}], plan_per_day=1e5))
    return _ok(rc == 0 and "," in out, "정상 포맷", "이상 " + fmt_rc(rc, out, err, 100))


@scenario("C28", CAT, "차분 테스트: 무작위 300개 입력을 독립 재구현과 대조", "break-even·Y1 이익·회수월·필요현금 전부 일치")
def c28(wd):
    rng = random.Random(2026)
    mism = 0
    for _ in range(300):
        price = rng.uniform(1, 200)
        var = rng.uniform(0, price * 1.2)
        fixed = rng.uniform(0, 80000)
        startup = rng.uniform(0, 200000)
        ramp = [rng.uniform(0, 300) for _ in range(12)]
        days = rng.choice([20, 22, 26, 30])
        s = spec(price=price, variable=[{"cost": var}], fixed_monthly=[{"cost": fixed}], startup=[{"cost": startup}],
                 days_per_month=days, plan_per_day=ramp[-1], ramp_per_day=ramp)
        a = UE.analyse(s)
        cum, pay, low = -startup, None, -startup
        y1 = 0
        for m, r in enumerate(ramp, 1):
            prof = r * days * (price - var) - fixed
            y1 += prof
            cum += prof
            low = min(low, cum)
            if pay is None and cum >= 0:
                pay = m
        be = math.inf if price - var <= 0 else fixed / ((price - var) * days)
        same_be = (math.isinf(be) and math.isinf(a["breakeven_per_day"])) or abs(be - a["breakeven_per_day"]) < 1e-6
        if not (same_be and abs(y1 - a["year1_profit"]) < 1e-4 and pay == a["payback_month"] and abs(-low - a["cash_needed"]) < 1e-4):
            mism += 1
    return _ok(mism == 0, "300/300 일치", "%d/300 불일치" % mism, "high")
