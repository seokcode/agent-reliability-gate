from lib import *

VWM = load_mod(VW, "vw_under_test")
UEM = load_mod(CFO, "ue2")


def _ok(cond, good, bad, sev="med"):
    return ("PASS", good, "") if cond else ("ISSUE", bad, sev)


def gen_rows(n, rng, center=6.0, spread=0.3):
    rows = []
    for _ in range(n):
        w = center * rng.lognormvariate(0, spread)
        v = sorted([w * 0.35 * rng.uniform(.9, 1.1), w * 0.65 * rng.uniform(.9, 1.1), w * rng.uniform(.9, 1.1), w * 1.45 * rng.uniform(.9, 1.1)])
        rows.append([round(x, 2) for x in v])
    return rows


def write_csv(path, rows, header="too_cheap,cheap,expensive,too_expensive", bom=False, sep="\n"):
    with open(path, "w", encoding="utf-8-sig" if bom else "utf-8", newline="") as fh:
        fh.write(header + "\n" + sep.join(",".join(str(x) for x in r) for r in rows) + "\n")


def vw(wd, src, *args):
    return run(VW, [src] + list(args), wd)


P = "Pricing"


@scenario("V01", P, "알려진 분포 → PMC≤OPP≤IPP≤PME 및 교차점 정합", "순서 성립, OPP에서 too_cheap≈too_expensive")
def v01(wd):
    rows = gen_rows(400, random.Random(1))
    res = VWM.analyse([tuple(r) for r in rows])
    p = res["points"]
    n = len(rows)
    tc = sum(1 for r in rows if r[0] >= p["OPP"]) / n
    te = sum(1 for r in rows if r[3] <= p["OPP"]) / n
    ordered = p["PMC"] <= p["OPP"] <= p["IPP"] <= p["PME"]
    return _ok(ordered and abs(tc - te) < 0.02, "PMC %.2f ≤ OPP %.2f ≤ IPP %.2f ≤ PME %.2f, OPP에서 %.2f≈%.2f" % (p["PMC"], p["OPP"], p["IPP"], p["PME"], tc, te),
               "정합 실패 %s tc=%.3f te=%.3f" % (p, tc, te), "high")


@scenario("V02", P, "$6.50이 범위 안/위/아래인지 판정(--price)", "inside/above/below 정확")
def v02(wd):
    rows = gen_rows(200, random.Random(2), center=6.0)
    write_csv(os.path.join(wd, "a.csv"), rows)
    res = VWM.analyse([tuple(r) for r in rows])
    lo, hi = res["range"]
    out = []
    for price, want in ((lo - 0.5, "below"), ((lo + hi) / 2, "inside"), (hi + 1, "above")):
        rc, o, e = vw(wd, os.path.join(wd, "a.csv"), "--price", "%.2f" % price)
        out.append(("**%s**" % want) in o)
    return _ok(all(out), "below/inside/above 3종 정확 (범위 $%.2f~$%.2f)" % (lo, hi), "판정 불일치 %s" % out)


@scenario("V03", P, "CSV와 답변 폴더 입력이 같은 데이터에서 같은 결과", "동일")
def v03(wd):
    rows = gen_rows(60, random.Random(3))
    write_csv(os.path.join(wd, "a.csv"), rows)
    d = os.path.join(wd, "answers")
    for i, r in enumerate(rows):
        wjson(d + "/P%03d.json" % i, dict(zip(["price_too_cheap", "price_cheap", "price_expensive", "price_too_expensive"], r)))
    a = vw(wd, os.path.join(wd, "a.csv"), "--json")[1]
    b = vw(wd, d, "--json")[1]
    return _ok(a == b and a, "동일", "불일치")


@scenario("V04", P, "엑셀이 저장한 UTF-8 BOM CSV", "정상 파싱(실제 설문 CSV의 흔한 형태)")
def v04(wd):
    write_csv(os.path.join(wd, "b.csv"), gen_rows(50, random.Random(4)), bom=True)
    rc, o, e = vw(wd, os.path.join(wd, "b.csv"))
    return _ok(rc == 0, "정상", "BOM 때문에 첫 헤더 'too_cheap'를 못 찾아 전원 탈락: " + fmt_rc(rc, o, e, 140), "med")


@scenario("V05", P, "CSV 헤더 대소문자/공백/추가 열", "추가 열은 무시, 대소문자 차이는 안내되어야 함")
def v05(wd):
    rows = gen_rows(30, random.Random(5))
    write_csv(os.path.join(wd, "c.csv"), [r + ["x"] for r in rows], header="too_cheap,cheap,expensive,too_expensive,extra")
    ok1 = vw(wd, os.path.join(wd, "c.csv"))[0] == 0
    write_csv(os.path.join(wd, "d.csv"), rows, header="Too Cheap,Cheap,Expensive,Too Expensive")
    rc, o, e = vw(wd, os.path.join(wd, "d.csv"))
    msg = e.strip()
    return ("NOTE", "추가 열은 OK(%s). 헤더가 'Too Cheap' 형태면 전원 탈락 후 오류 메시지가 '%s'뿐이라 원인이 헤더명임을 알려주지 않음" % (ok1, msg[:90]), "low") if rc != 0 else ("PASS", "관대한 헤더", "")


@scenario("V06", P, "통화표기: '$5.50', '1,200', 유럽식 '6,50'", "미국식은 정상, 쉼표 소수는 감지/경고")
def v06(wd):
    f = VWM._f
    us = (f("$5.50"), f("1,200"))
    eu = f("6,50")
    return _ok(eu is None or abs(eu - 6.5) < 1e-9, "정상", "'$5.50'→%s, '1,200'→%s 정상이나 유럽식 소수 '6,50'은 650으로 조용히 100배 오독(경고 없음). 쉼표 소수 국가의 설문 CSV에서 가격 범위가 틀어짐" % us + "" if False else
               "'$5.50'→%s, '1,200'→%s 정상. 그러나 쉼표 소수 '6,50'→%s로 조용히 100배 오독(경고 없음)" % (us[0], us[1], eu), "med")


@scenario("V07", P, "불완전/순서 어긋난 응답 제외·집계", "dropped 건수 보고")
def v07(wd):
    rows = gen_rows(40, random.Random(7))
    rows += [[5, 3, 8, 9], ["", 1, 2, 3], [1, 2, 3, ""]]
    write_csv(os.path.join(wd, "e.csv"), rows)
    rc, o, e = vw(wd, os.path.join(wd, "e.csv"))
    return _ok("3 dropped" in o, "3건 제외 보고", "보고 이상: " + o[:150])


@scenario("V08", P, "표본 4건 / 정확히 5건", "4=오류, 5=동작")
def v08(wd):
    r = []
    for n in (4, 5):
        write_csv(os.path.join(wd, "f%d.csv" % n), gen_rows(n, random.Random(8)))
        r.append(vw(wd, os.path.join(wd, "f%d.csv" % n))[0])
    return _ok(r == [2, 0], "4건 거부, 5건 허용", str(r))


@scenario("V09", P, "모든 응답이 동일한 값", "크래시 없이 n/a")
def v09(wd):
    write_csv(os.path.join(wd, "g.csv"), [[2, 4, 6, 8]] * 10)
    rc, o, e = vw(wd, os.path.join(wd, "g.csv"))
    return _ok(rc == 0 and not crashed(e), "처리됨: " + [l for l in o.splitlines() if "Acceptable" in l][0], "이상: " + fmt_rc(rc, o, e, 120))


@scenario("V10", P, "이상치 1건(too_expensive=5000)이 해상도를 무너뜨리는가", "이상치 1건이 100명 결과를 흔들지 않아야 함")
def v10(wd):
    rows = gen_rows(99, random.Random(10))
    base = VWM.analyse([tuple(r) for r in rows])
    with_out = VWM.analyse([tuple(r) for r in rows + [[3, 5, 8, 5000]]])
    d = abs((with_out["points"]["OPP"] or 0) - base["points"]["OPP"])
    return _ok(d < 0.15, "OPP 변화 $%.2f" % d, "이상치 1건으로 격자 간격이 0.01→약 $12.5로 커져 OPP가 $%.2f→$%s로 이동, PMC %s→%s. 설문 이상치 처리/윈저라이징 없음" % (
        base["points"]["OPP"], with_out["points"]["OPP"] and round(with_out["points"]["OPP"], 2), round(base["points"]["PMC"], 2), with_out["points"]["PMC"] and round(with_out["points"]["PMC"], 2)), "med")


@scenario("V11", P, "아주 낮은 가격(0.01~0.05)", "해상도 충분")
def v11(wd):
    rows = [[0.01, 0.02, 0.03, 0.05], [0.01, 0.015, 0.025, 0.04], [0.012, 0.02, 0.03, 0.05], [0.011, 0.018, 0.028, 0.045], [0.013, 0.02, 0.031, 0.048]] * 4
    res = VWM.analyse([tuple(r) for r in rows])
    return ("NOTE", "격자 간격 하한이 0.01이라 0.01~0.05 범위에서는 점추정 해상도가 5단계뿐(OPP=%s). 단가가 센트 단위인 상품(광고 CPM, 마이크로 결제)에는 부정확" % res["points"]["OPP"], "low")


@scenario("V12", P, "원화 단위 큰 가격(3,000~12,000)", "정상 범위")
def v12(wd):
    rows = [[round(x * 1000) for x in r] for r in gen_rows(100, random.Random(12), center=6.5)]
    res = VWM.analyse([tuple(r) for r in rows])
    return _ok(all(v and 1000 < v < 20000 for v in res["points"].values()), "OPP ₩%.0f (통화 기호는 $ 고정 출력)" % res["points"]["OPP"], "범위 이상")


@scenario("V13", P, "입력 경로 오류: 빈 폴더 / 없는 CSV / 지원 안 하는 확장자", "깨끗한 오류")
def v13(wd):
    os.makedirs(os.path.join(wd, "empty"), exist_ok=True)
    rs = [vw(wd, os.path.join(wd, "empty")), vw(wd, os.path.join(wd, "no.csv")), vw(wd, os.path.join(wd, "x.xlsx"))]
    return _ok(all(r[0] == 2 and not crashed(r[2]) for r in rs), "3종 exit 2", [fmt_rc(*r, n=80) for r in rs].__str__())


@scenario("V14", P, "답변 폴더에 객체가 아닌 JSON(배열/null)", "해당 건만 제외")
def v14(wd):
    d = os.path.join(wd, "answers")
    for i, r in enumerate(gen_rows(10, random.Random(14))):
        wjson(d + "/P%03d.json" % i, dict(zip(["price_too_cheap", "price_cheap", "price_expensive", "price_too_expensive"], r)))
    wtext(d + "/P099.json", "[1,2,3]")
    rc, o, e = vw(wd, d)
    return _ok(rc == 0, "제외 처리", "AttributeError traceback(%s). panel.py는 같은 입력을 '무효'로 처리하는데 이쪽은 비일관" % last_line(e), "low")


@scenario("V15", P, "--json 출력이 엄격 JSON인가(교차점 없음 포함)", "null 사용, 파싱 가능")
def v15(wd):
    write_csv(os.path.join(wd, "h.csv"), gen_rows(30, random.Random(15)))
    rc, o, e = vw(wd, os.path.join(wd, "h.csv"), "--json")
    try:
        d = json.loads(o, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
        return ("PASS", "파싱 성공 dropped=%s" % d["dropped"], "")
    except ValueError as x:
        return ("ISSUE", "비표준 토큰 " + str(x), "low")


@scenario("V16", P, "양극화된 응답(절반은 0.5에서 too_cheap, 나머지는 5에서 cheap)", "저품질 응답이면 범위가 의심스럽다는 경고")
def v16(wd):
    rows = [(0.5, 5, 6, 7), (0.5, 5, 6, 7), (0.6, 5, 6, 7), (0.7, 5, 6, 7), (0.8, 5, 6, 7)] * 2
    res = VWM.analyse(rows)
    p = res["points"]
    txt = VWM.report(res, 0, price=5.5)
    warn = "warn" in txt.lower() or "unreliable" in txt.lower()
    return ("NOTE", "PMC=OPP=$%.2f(=거의 0원), IPP=$%.2f, 범위 $%.2f~$%.2f를 경고 없이 '정상 범위'로 보고. 응답이 한 점에 몰리면 점들이 퇴화하지만 품질 경고 장치 없음" % (p["PMC"], p["IPP"], p["PMC"], p["PME"]), "low") if not warn else ("PASS", "경고 있음", "")


@scenario("V17", P, "짝수 표본의 중앙값", "표준 중앙값(두 값의 평균)")
def v17(wd):
    rows = [(1, 2, 3, 10), (1, 2, 3, 20), (1, 2, 3, 30), (1, 2, 3, 40), (1, 2, 3, 50), (1, 2, 3, 60)]
    m = VWM.analyse(rows)["median"]["too_expensive"]
    return _ok(abs(m - 35) < 1e-9, "35", "표준 중앙값 35인데 %s 반환(상위 중앙값). 보고서의 'Median answers'가 짝수 n에서 치우침" % m, "low")


# ───────────────────────── plan ─────────────────────────
PL = "Plan"


def plan_dir(wd, numbers=None, panel_res=None, extra=None):
    d = os.path.join(wd, "founder")
    os.makedirs(d, exist_ok=True)
    if numbers is not None:
        (wtext if isinstance(numbers, str) else wjson)(os.path.join(d, "numbers.json"), numbers)
    if panel_res is not None:
        wjson(os.path.join(d, "panel", "results.json"), panel_res)
    for k, v in (extra or {}).items():
        wtext(os.path.join(d, k), v)
    return d


def pres(buys, answered, biz="T"):
    return {"business": biz, "buys": buys, "passes": answered - buys, "answered": answered, "buy_rate": buys / answered}


def check(wd, *a):
    return run(PLAN, ["--dir", os.path.join(wd, "founder"), "--check"] + list(a), wd)


@scenario("L01", PL, "README 예시(숫자 + 구매율 40%) → Profitable", "Profitable, 체크 4개 ✓")
def l01(wd):
    plan_dir(wd, rjson(CFO_EX), pres(40, 100))
    rc, o, e = check(wd)
    return _ok(rc == 0 and "Profitable" in o and o.count("✓") == 4, "Profitable ✓×4", "이상: " + o)


@scenario("L02", PL, "numbers.json 없음 → Incomplete", "Incomplete, exit 1, 플랜에 안내 문구")
def l02(wd):
    plan_dir(wd, None, pres(40, 100))
    rc, o, e = check(wd)
    rc2, o2, e2 = run(PLAN, ["--dir", os.path.join(wd, "founder")], wd)
    plan = open(os.path.join(wd, "founder", "business-plan.md"), encoding="utf-8").read()
    return _ok("Incomplete" in o and rc == 1 and "Run /founder-cfo" in plan, "Incomplete + 안내", "이상 " + o)


@scenario("L03", PL, "숫자만 있고 패널 결과 없음", "수요 검증 없이 Profitable이면 안 됨(README: 패널 구매 필요)")
def l03(wd):
    plan_dir(wd, rjson(CFO_EX), None)
    rc, o, e = check(wd)
    return _ok("Profitable" not in o, "수요 미검증 표시", "패널을 한 번도 돌리지 않았는데 'Verdict: Profitable'(exit 0) 판정. README는 'enough of the panel buys'를 조건으로 명시하나 패널 부재는 조용히 건너뜀 → 가장 위험한 오판", "high")


@scenario("L04", PL, "구매율 20% < 25% 기준 / --min-buy-rate 0.15 완화", "Not yet → Profitable 전환")
def l04(wd):
    plan_dir(wd, rjson(CFO_EX), pres(20, 100))
    a = check(wd)
    b = check(wd, "--min-buy-rate", "0.15")
    return _ok("Not yet" in a[1] and "Profitable" in b[1], "기준 변경에 따라 전환", "a=%s b=%s" % (a[1], b[1]))


@scenario("L05", PL, "패널 3명만 답하고 전원 구매(3/3=100%)", "표본 부족이면 통과시키지 않아야 함")
def l05(wd):
    plan_dir(wd, rjson(CFO_EX), pres(3, 3))
    rc, o, e = check(wd)
    return _ok("Profitable" not in o, "표본 부족 처리", "3명 응답(100명 중)만으로 구매율 100% → Profitable. 최소 응답 수 검증 없음", "high")


@scenario("L06", PL, "건당 손실 + 연 손실", "Not yet, 실패 항목에 숫자 표기")
def l06(wd):
    plan_dir(wd, spec(price=3, variable=[{"cost": 4}]), pres(40, 100))
    rc, o, e = check(wd)
    return _ok("Not yet" in o and o.count("✗") >= 2 and rc == 1, "Not yet ✗×%d" % o.count("✗"), "이상: " + o)


@scenario("L07", PL, "break-even이 capacity 초과 / 영원히 도달 불가", "각각 ✗ 와 'never reached'")
def l07(wd):
    plan_dir(wd, spec(capacity_per_day=10, fixed_monthly=[{"cost": 6000}], plan_per_day=5))
    a = check(wd)
    plan_dir(wd, spec(price=4, variable=[{"cost": 4}], capacity_per_day=10))
    b = check(wd)
    return _ok("✗ Break-even" in a[1] and "never reached" in b[1], "두 경우 모두 ✗", "a=%s b=%s" % (a[1], b[1]))


@scenario("L08", PL, "연 영업이익은 흑자지만 시작비 미회수·필요현금 막대", "'Profitable' 라벨이 오해를 부르지 않는지")
def l08(wd):
    s = spec(startup=[{"cost": 900000}])
    plan_dir(wd, s, pres(40, 100))
    rc, o, e = check(wd)
    a = UEM.analyse(s)
    return ("NOTE", "판정=%s. 시작비 $900,000을 1년 내 회수 못하고(payback=%s) 필요현금 $%s인데도 검사 항목에 회수기간·현금이 없어 'Profitable'. README에 '영업이익' 기준이라고 적혀 있으나 라벨은 사업 전체 수익성처럼 읽힘" % (
        o.split("\n")[0].replace("Verdict: ", ""), a["payback_month"], "{:,.0f}".format(a["cash_needed"])), "med")


@scenario("L09", PL, "깨진 numbers.json / 필수키 누락 results.json", "깨끗한 오류")
def l09(wd):
    plan_dir(wd, "{bad json", None)
    a = check(wd)
    plan_dir(wd, rjson(CFO_EX), {"buy_rate": 0.5})
    b = check(wd)
    return _ok(not crashed(a[2] + b[2]), "깨끗한 오류", "깨진 numbers.json=%s / results.json 키 누락=%s" % (
        "ok" if not crashed(a[2]) else "CRASH(" + last_line(a[2]) + ")", "ok" if not crashed(b[2]) else "CRASH(" + last_line(b[2]) + ")"), "med")


@scenario("L10", PL, "서로 다른 사업의 numbers.json과 panel results.json", "불일치 감지")
def l10(wd):
    s = spec(business="Cafe A")
    plan_dir(wd, s, pres(50, 100, biz="SaaS B (완전히 다른 사업)"))
    rc, o, e = check(wd)
    return _ok("Profitable" not in o, "불일치 감지", "다른 사업의 패널 결과(SaaS B)와 카페 숫자를 합쳐 '%s' 판정. business 필드 대조 없음 → 이전 실험의 results.json이 남아 있으면 오판" % o.split("\n")[0], "med")


@scenario("L11", PL, "플랜 조립: 제목·섹션·누락 목록·헤딩 강등", "idea.md H1을 제목으로, 누락 섹션 안내")
def l11(wd):
    plan_dir(wd, rjson(CFO_EX), pres(40, 100), extra={"idea.md": "# Moss\n- x", "board.md": "# Board\n## Votes\nhi"})
    run(PLAN, ["--dir", os.path.join(wd, "founder")], wd)
    t = open(os.path.join(wd, "founder", "business-plan.md"), encoding="utf-8").read()
    ok = t.startswith("# Moss · Business plan") and "### Votes" in t and "## Not done yet" in t and "run /founder-competitors" in t
    return _ok(ok, "구성 정상", "구성 이상\n" + t[:300])


@scenario("L12", PL, "founder/ 폴더 없음", "exit 2와 안내")
def l12(wd):
    rc, o, e = run(PLAN, ["--dir", os.path.join(wd, "nope")], wd)
    return _ok(rc == 2 and "Run the other founder skills first" in e, "안내 정상", fmt_rc(rc, o, e))
