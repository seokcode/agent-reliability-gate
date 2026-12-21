from lib import *

CAT = "Panel"
PM = load_mod(PANEL, "panel_under_test")


def _ok(cond, good, bad, sev="med"):
    return ("PASS", good, "") if cond else ("ISSUE", bad, sev)


def cust(**kw):
    c = rjson(CUST_EX)
    c.update(kw)
    return c


def counts(cards, key):
    d = {}
    for c in cards:
        d[c[key]] = d.get(c[key], 0) + 1
    return d


@scenario("P01", CAT, "예시 고객으로 100명 배분: 세그먼트·행동 쿼터 정확도", "45/40/15, 20/18/15/15/12/10/10 정확히 일치")
def p01(wd):
    rc, o, e = panel_init(wd)
    cards = personas(wd)
    seg, beh = counts(cards, "segment"), counts(cards, "behaviour")
    ok = len(cards) == 100 and sorted(seg.values()) == [15, 40, 45] and sorted(beh.values()) == [10, 10, 12, 15, 15, 18, 20]
    return _ok(ok, "쿼터 정확 %s" % seg, "쿼터 불일치 %s %s" % (seg, beh), "high")


@scenario("P02", CAT, "같은 시드 재현성 / 다른 시드 차이", "같은 시드=동일 카드, 다른 시드=다른 카드")
def p02(wd):
    panel_init(wd, seed=7)
    a = personas(wd)
    panel_init(wd, seed=7)
    b = personas(wd)
    panel_init(wd, seed=8)
    c = personas(wd)
    return _ok(a == b and a != c, "재현성 확인", "재현성 문제 same=%s diff=%s" % (a == b, a != c), "high")


@scenario("P03", CAT, "시드 생략 시 임의 시드 기록 → 기록된 시드로 재현", "panel.json의 시드로 동일 카드 복원")
def p03(wd):
    panel_init(wd, seed=None)
    st = rjson(os.path.join(wd, "panel", "panel.json"))
    a = personas(wd)
    panel_init(wd, seed=st["seed"])
    return _ok(a == personas(wd), "시드 %s로 재현" % st["seed"], "재현 실패")


@scenario("P04", CAT, "n=1, n=3, n=0, n=-5", "소규모는 동작, 0·음수는 깨끗한 오류")
def p04(wd):
    r = {}
    for n in (1, 3, 0, -5):
        rc, o, e = panel_init(wd, n=n)
        r[n] = (rc, crashed(e))
    ok = r[1][0] == 0 and r[3][0] == 0 and r[0] == (2, False) and r[-5] == (2, False)
    return _ok(ok, "소규모 OK, 0/-5 exit 2", "결과 %s" % r)


@scenario("P05", CAT, "n=250: 이름·ID 유일성", "중복 없음")
def p05(wd):
    panel_init(wd, n=250)
    cards = personas(wd)
    return _ok(len({c["name"] for c in cards}) == 250 and len({c["id"] for c in cards}) == 250, "250명 이름·ID 유일", "중복 발생")


@scenario("P06", CAT, "share 합이 1이 아닌 입력(3:2:1)", "비율로 정규화")
def p06(wd):
    c = cust(segments=[{"name": "A", "share": 3, "income": [1, 2]}, {"name": "B", "share": 2, "income": [1, 2]}, {"name": "C", "share": 1, "income": [1, 2]}])
    panel_init(wd, c)
    return _ok(sorted(counts(personas(wd), "segment").values()) == [17, 33, 50], "50/33/17", "정규화 이상 %s" % counts(personas(wd), "segment"))


@scenario("P07", CAT, "한 세그먼트 share=0", "0명 배정")
def p07(wd):
    c = cust(segments=[{"name": "A", "share": 1, "income": [1000, 2000]}, {"name": "B", "share": 0, "income": [1000, 2000]}])
    rc, o, e = panel_init(wd, c)
    return _ok(rc == 0 and counts(personas(wd), "segment") == {"A": 100}, "B 0명", "이상 " + fmt_rc(rc, o, e, 100))


@scenario("P08", CAT, "모든 share=0", "깨끗한 오류 또는 균등 배분")
def p08(wd):
    c = cust(segments=[{"name": "A", "share": 0, "income": [1, 2]}, {"name": "B", "share": 0, "income": [1, 2]}])
    rc, o, e = panel_init(wd, c)
    return _ok(not crashed(e), "처리됨 " + fmt_rc(rc, o, e, 80), "IndexError 등 traceback: " + last_line(e), "low")


@scenario("P09", CAT, "음수 share", "검증 또는 안전 처리")
def p09(wd):
    c = cust(segments=[{"name": "A", "share": 2, "income": [1, 2]}, {"name": "B", "share": -1, "income": [1, 2]}])
    rc, o, e = panel_init(wd, c)
    if rc == 0:
        return ("ISSUE", "음수 share를 검증 없이 수용, 분포 %s" % counts(personas(wd), "segment"), "low")
    return ("PASS", "거부", "")


@scenario("P10", CAT, "income 입력 오류: 순서 뒤집힘 / 요소 1개 / '50k' 문자열", "순서 뒤집힘은 허용, 나머지는 깨끗한 오류")
def p10(wd):
    r = {}
    for k, inc in (("뒤집힘", [150000, 38000]), ("1개", [100]), ("50k", ["50k", "90k"])):
        c = cust(segments=[{"name": "A", "share": 1, "income": inc}])
        rc, o, e = panel_init(wd, c)
        r[k] = "ok" if rc == 0 else ("CRASH" if crashed(e) else "err")
    bad = [k for k, v in r.items() if v == "CRASH"]
    return _ok(not bad, "모두 처리 %s" % r, "traceback 발생: %s (%s)" % (bad, r), "med")


@scenario("P11", CAT, "age 입력: 누락 / 뒤집힘 [38,24] / 소수", "누락=기본 25~45, 뒤집힘은 깨끗한 오류")
def p11(wd):
    r = {}
    c = cust()
    c.pop("age")
    r["누락"] = panel_init(wd, c)[0]
    r["뒤집힘"] = panel_init(wd, cust(age=[38, 24]))
    rv = r["뒤집힘"]
    return _ok(r["누락"] == 0 and rv[0] != 1 and not crashed(rv[2]), "정상", "age 뒤집힘이 traceback: " + last_line(rv[2]), "low")


@scenario("P12", CAT, "필수 필드 누락 / objections 빈 배열", "깨끗한 오류")
def p12(wd):
    res = []
    for k in ("target", "objections", "behaviours"):
        c = cust()
        c.pop(k)
        res.append(panel_init(wd, c)[0] == 2)
    res.append(panel_init(wd, cust(objections=[]))[0] == 2)
    return _ok(all(res), "4종 모두 exit 2", str(res))


@scenario("P13", CAT, "customer.json이 깨진 JSON", "깨끗한 오류")
def p13(wd):
    rc, o, e = panel_init(wd, "{oops")
    return _ok(rc == 2 and not crashed(e), "깨끗한 오류", "JSONDecodeError traceback: " + last_line(e), "med")


@scenario("P14", CAT, "pitch 누락 / 빈 파일 / 공백만", "깨끗한 오류")
def p14(wd):
    rs = []
    for pitch in ("", "   \n  "):
        rs.append(panel_init(wd, pitch=pitch)[0] == 2)
    c = os.path.join(wd, "customer.json")
    shutil.copy(CUST_EX, c)
    rc, o, e = run(PANEL, ["--dir", os.path.join(wd, "p2"), "init", "--customer", c, "--pitch", os.path.join(wd, "none.md")], wd)
    rs.append(rc == 2 and not crashed(e))
    return _ok(all(rs), "3종 모두 exit 2", str(rs))


@scenario("P15", CAT, "brief 생성: 치환 누락·중괄호·한글 pitch", "플레이스홀더 잔존 없음, pitch 원문 포함")
def p15(wd):
    pitch = "동네 분식집 '떡볶이 {세트}' 6,500원. 가격표: {price} {0} %s"
    c = cust(business="분식집", target="서울 직장인 25~40", objections=["양이 적어 보임", "{비싸다}"])
    rc, o, e = panel_init(wd, c, pitch, n=12)
    rc2, o2, e2 = panel(wd, "prompts")
    b = open(os.path.join(wd, "panel", "briefs", "P001.md"), encoding="utf-8").read()
    ok = rc == 0 and rc2 == 0 and pitch in b and "{name}" not in b and "{segment}" not in b
    return _ok(ok, "원문 포함, 잔존 플레이스홀더 없음 (%d briefs, 2 waves)" % 12, "brief 이상 " + fmt_rc(rc2, o2, e2, 120))


@scenario("P16", CAT, "prompts --wave 0", "깨끗한 오류")
def p16(wd):
    panel_init(wd, n=5)
    rc, o, e = panel(wd, "prompts", "--wave", "0")
    return _ok(rc == 2 and not crashed(e), "깨끗한 오류", "ValueError traceback: " + last_line(e), "low")


@scenario("P17", CAT, "답변 전 status/check/tally", "status는 0 answered, check는 exit 1, tally는 깨끗한 오류")
def p17(wd):
    panel_init(wd, n=10)
    s = panel(wd, "status")
    c = panel(wd, "check")
    t = panel(wd, "tally")
    ok = "0 answered, 10 to go" in s[1] and c[0] == 1 and t[0] == 2 and not crashed(t[2])
    return _ok(ok, "정상", "status=%r check=%s tally=%s" % (s[1], c[0], fmt_rc(*t, n=100)))


@scenario("P18", CAT, "합성 답변 100건 → check → tally: 독립 재집계와 대조", "buys/passes/세그먼트별 구매율 일치")
def p18(wd):
    panel_init(wd)
    synth_answers(wd, 6.5, random.Random(1), wtp_ref=7.0)
    chk = panel(wd, "check")
    rc, o, e = panel(wd, "tally")
    res = rjson(os.path.join(wd, "panel", "results.json"))
    ans = [rjson(os.path.join(wd, "panel", "answers", f)) for f in sorted(os.listdir(os.path.join(wd, "panel", "answers")))]
    yes = sum(1 for a in ans if a["buys"])
    cards = {c["id"]: c for c in personas(wd)}
    seg = {}
    for a in ans:
        seg.setdefault(cards[a["id"]]["segment"], []).append(a["buys"])
    seg_ok = all(abs(rate - sum(v) / len(v)) < 1e-9 for name, n, rate in res["by_segment"] for v in [seg[name]])
    return _ok(chk[0] == 0 and res["buys"] == yes and res["answered"] == 100 and seg_ok,
               "buy %d/100 일치 (※합성 답변)" % yes, "집계 불일치", "high")


@scenario("P19", CAT, "save: 설명문+코드펜스 JSON / 깨진 응답 / 없는 ID", "앞의 둘은 구분 처리")
def p19(wd):
    panel_init(wd, n=5)
    good = {"id": "P001", "buys": True, "reason_code": "need", "reason": "ok"}
    reply = "Sure! Here is my answer:\n```json\n%s\n```\nHope that helps." % json.dumps(good)
    a = panel(wd, "save", "P001", stdin=reply)
    b = panel(wd, "save", "P002", stdin="I would not buy it. {maybe} later")
    c = panel(wd, "save", "P999", stdin=json.dumps(good))
    ok = a[0] == 0 and b[0] == 2 and c[0] == 2 and not crashed(a[2] + b[2] + c[2])
    return _ok(ok, "펜스 JSON 저장, 깨진 응답·없는 ID 거부", "a=%s b=%s c=%s" % (fmt_rc(*a, n=80), fmt_rc(*b, n=80), fmt_rc(*c, n=80)))


@scenario("P20", CAT, "이미 유효한 답이 있는 버이어에 save가 잘못된 응답을 받음", "기존 유효 답변은 보존되어야 함")
def p20(wd):
    panel_init(wd, n=5)
    good = {"id": "P001", "buys": True, "reason_code": "need", "reason": "ok"}
    panel(wd, "save", "P001", stdin=json.dumps(good))
    panel(wd, "save", "P001", stdin=json.dumps({"id": "P001", "buys": "yes", "reason_code": "need", "reason": "x"}))
    exists = os.path.exists(os.path.join(wd, "panel", "answers", "P001.json"))
    return _ok(exists, "기존 답변 보존", "잘못된 재저장 한 번으로 기존의 유효한 답변 파일이 삭제됨(데이터 손실)", "med")


@scenario("P21", CAT, "답변 검증: 잘못된 id / buys 문자열 / reason_code 오류", "check가 각각 지적하고 tally에서 제외")
def p21(wd):
    panel_init(wd, n=5)
    d = os.path.join(wd, "panel", "answers")
    os.makedirs(d, exist_ok=True)
    wjson(d + "/P001.json", {"id": "P009", "buys": True, "reason_code": "need", "reason": "x"})
    wjson(d + "/P002.json", {"id": "P002", "buys": "true", "reason_code": "need", "reason": "x"})
    wjson(d + "/P003.json", {"id": "P003", "buys": True, "reason_code": "bored", "reason": "x"})
    wjson(d + "/P004.json", {"id": "P004", "buys": False, "reason_code": "price", "reason": "x"})
    wtext(d + "/P005.json", "not json")
    c = panel(wd, "check")
    t = panel(wd, "tally")
    ok = c[0] == 1 and c[1].count("\n") == 4 and "1 buy" not in t[1] and "0 buy · 1 pass" in t[1]
    return _ok(ok, "4건 지적, 유효 1건만 집계", "check=%r tally=%r" % (c[1], t[1]))


@scenario("P22", CAT, "답변 파일이 JSON null / 숫자 / 객체배열", "깨끗하게 '유효하지 않음' 처리")
def p22(wd):
    panel_init(wd, n=5)
    d = os.path.join(wd, "panel", "answers")
    os.makedirs(d, exist_ok=True)
    wtext(d + "/P001.json", "null")
    r = panel(wd, "check")
    wtext(d + "/P001.json", "5")
    r2 = panel(wd, "check")
    wtext(d + "/P001.json", '[{"a":1}]')
    r3 = panel(wd, "check")
    cr = [crashed(x[2]) for x in (r, r2, r3)]
    return _ok(not any(cr), "모두 처리", "비객체 JSON에서 TypeError traceback (null/5/객체배열 = %s). 하위 에이전트가 JSON 객체 아닌 걸 쓰면 check·tally 전체가 중단" % cr, "med")


@scenario("P23", CAT, "답변에 페르소나 키(segment/income) 에코", "페르소나 원본이 유지되어야 함")
def p23(wd):
    panel_init(wd, n=30)
    synth_answers(wd, 6.5, random.Random(3))
    cards = personas(wd)
    p = os.path.join(wd, "panel", "answers", "P001.json")
    a = rjson(p)
    a["segment"] = "ECHOED-WRONG"
    wjson(p, a)
    t = panel(wd, "tally")
    res = rjson(os.path.join(wd, "panel", "results.json")) if t[0] == 0 else {}
    segs = [s for s, n, r in res.get("by_segment", [])]
    p2 = os.path.join(wd, "panel", "answers", "P002.json")
    b = rjson(p2)
    b["income"] = "about 80k"
    wjson(p2, b)
    t2 = panel(wd, "tally")
    return _ok("ECHOED-WRONG" not in segs and t2[0] == 0, "유지", "답변의 키가 페르소나를 덮어씀: segment 에코 → 가짜 그룹 생성=%s, income 문자열 → %s" % ("ECHOED-WRONG" in segs, fmt_rc(*t2, n=100)), "med")


@scenario("P24", CAT, "reason이 null/숫자인 답변", "tally·results.md 생성 가능")
def p24(wd):
    panel_init(wd, n=6)
    d = os.path.join(wd, "panel", "answers")
    os.makedirs(d, exist_ok=True)
    for i in range(1, 7):
        wjson(d + "/P%03d.json" % i, {"id": "P%03d" % i, "buys": False, "reason_code": "price", "reason": None if i == 1 else "too much", "would_change_my_mind": None})
    t = panel(wd, "tally")
    return _ok(not crashed(t[2]), "정상 " + t[1].strip()[:60], "reason=null에서 results.md 생성 중 traceback: " + last_line(t[2]), "med")


@scenario("P25", CAT, "일부만 답한 패널(5/100)로 tally", "headline이 표본 부족을 드러내야 함")
def p25(wd):
    panel_init(wd)
    synth_answers(wd, 6.5, random.Random(5), only=5)
    t = panel(wd, "tally")
    md = open(os.path.join(wd, "panel", "results.md"), encoding="utf-8").read()
    return ("NOTE", "5/100만 답해도 tally 성공(exit %s). 헤드라인 '%s'. 최소 응답 수 경고 없음(누락 95건은 한 줄로만 표기)" % (t[0], md.splitlines()[2][:70]), "med")


@scenario("P26", CAT, "작은 표본의 '(thin)' 표시·소득 구간", "n<8 그룹에 thin 표시")
def p26(wd):
    panel_init(wd, n=20)
    synth_answers(wd, 6.5, random.Random(6))
    panel(wd, "tally")
    md = open(os.path.join(wd, "panel", "results.md"), encoding="utf-8").read()
    return _ok("(thin)" in md, "thin 표시 존재", "thin 표시 누락")


@scenario("P27", CAT, "재-init(다른 pitch·시드) 시 이전 답변 잔존", "이전 답변이 새 패널에 섞이지 않아야 함")
def p27(wd):
    panel_init(wd, pitch="Old pitch $6.50", seed=7)
    synth_answers(wd, 6.5, random.Random(1))
    panel(wd, "tally")
    old = rjson(os.path.join(wd, "panel", "results.json"))["buy_rate"]
    panel_init(wd, pitch="NEW pitch with a free sample, $3.00", seed=99)
    chk = panel(wd, "check")
    pr = panel(wd, "prompts")
    t = panel(wd, "tally")
    new = rjson(os.path.join(wd, "panel", "results.json"))["buy_rate"]
    stale = "all answers present" in chk[1] and "every buyer has a valid answer" in pr[1]
    return _ok(not stale, "새 패널로 초기화됨", "재-init 후에도 이전 답변 100건이 '유효'로 남음(check: %r / prompts: %r). 새 pitch로 재테스트해도 구매율이 %.0f%% → %.0f%%로 그대로 재사용됨. "
               "founder-offer의 '재테스트' 절차가 조용히 무의미해짐" % (chk[1].strip(), pr[1].strip(), old * 100, new * 100), "high")


@scenario("P28", CAT, "'같은 시드 + --quick(n=20)'이 100명 패널과 비교 가능한가", "같은 시드면 앞 20명이 동일해야 비교 가능")
def p28(wd):
    panel_init(wd, n=100, seed=7)
    a = personas(wd)[:20]
    panel_init(wd, n=20, seed=7)
    b = personas(wd)
    same = sum(1 for x, y in zip(a, b) if x == y)
    return _ok(same == 20, "동일", "founder-offer SKILL이 말하는 '같은 시드로 재테스트'는 n이 다르면 카드가 달라짐(앞 20명 중 %d명만 동일). 전/후 비교의 모집단이 달라져 구매율 차이를 오해할 수 있음" % same, "med")
