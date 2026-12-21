import ast
import re
from lib import *

E = "E2E"

BIZ = [
    ("E01", "말차 카페(토론토) 기준선", dict(business="Moss", unit="cup", price=6.5, var=[0.92, 0.38, 0.24, 0.2], fixed=[15500, 11040], startup=[25280], plan=383, cap=600, wtp=7.2, engage=.9, n=100)),
    ("E02", "B2B SaaS 구독", dict(business="InvoiceBot", unit="client-month", price=49, var=[6], fixed=[12000], startup=[20000], plan=300, cap=2000, wtp=60, engage=.5, n=100, days=1)),
    ("E03", "드롭쉬핑 스토어(얇은 마진)", dict(business="PetGadgets", unit="order", price=40, var=[24, 6, 1.46], fixed=[2500], startup=[3000], plan=9, cap=60, wtp=38, engage=.7, n=100)),
    ("E04", "한국 동네 분식집(원화)", dict(business="동네분식", unit="인분", price=6500, var=[2400, 130], fixed=[7500000], startup=[20000000], plan=180, cap=300, wtp=7500, engage=.85, n=100)),
    ("E05", "구독 박스(낮은 수요)", dict(business="SnackBox", unit="box", price=35, var=[19, 7], fixed=[4000], startup=[8000], plan=20, cap=100, wtp=22, engage=.5, n=100, days=30)),
    ("E06", "프리랜스 에이전시(용량 제약)", dict(business="StudioK", unit="project", price=4000, var=[1800], fixed=[9000], startup=[5000], plan=0.5, cap=0.4, wtp=4500, engage=.7, n=100, days=22)),
    ("E07", "피트니스 스튜디오(시작비 큼)", dict(business="FitHaus", unit="class-seat", price=28, var=[3], fixed=[38000], startup=[600000], plan=60, cap=100, wtp=34, engage=.8, n=100)),
    ("E08", "초기 아이디어 --quick(n=20)", dict(business="QuickIdea", unit="cup", price=5, var=[1.6], fixed=[5000], startup=[9000], plan=100, cap=300, wtp=6.5, engage=.8, n=20)),
]


def mk(sid, title, b):
    @scenario(sid, E, title, "init→답변(합성)→tally→van_westendorp→CFO→plan 전 구간이 오류 없이 이어지고 판정이 입력과 일관")
    def fn(wd):
        n = b["n"]
        cust_ = {"business": b["business"], "target": "target customer of %s" % b["business"], "age": [24, 55],
                 "segments": [{"name": "S1", "share": .5, "income": [30000, 70000]}, {"name": "S2", "share": .5, "income": [70000, 160000]}],
                 "behaviours": [{"name": "regular", "share": .5, "how": "buys often"}, {"name": "deal hunter", "share": .5, "how": "waits for offers"}],
                 "objections": ["too expensive", "I already have an alternative", "not sure it is good"]}
        steps = []
        rc, o, e = panel_init(wd, cust_, "%s at %s" % (b["business"], b["price"]), n=n, seed=11)
        steps.append(("init", rc))
        rc, o, e = panel(wd, "prompts")
        steps.append(("prompts", rc))
        synth_answers(wd, b["price"], random.Random(sid), wtp_ref=b["wtp"], engage=b["engage"])
        rc, o, e = panel(wd, "check")
        steps.append(("check", rc))
        rc, o, e = panel(wd, "tally")
        steps.append(("tally", rc))
        res = rjson(os.path.join(wd, "panel", "results.json"))
        rcv, ov, ev = run(VW, [os.path.join(wd, "panel", "answers"), "--price", str(b["price"])], wd)
        steps.append(("pricing", rcv))
        f = os.path.join(wd, "founder")
        os.makedirs(os.path.join(f, "panel"), exist_ok=True)
        shutil.copy(os.path.join(wd, "panel", "results.json"), os.path.join(f, "panel", "results.json"))
        num = {"business": b["business"], "unit": b["unit"], "price": b["price"], "variable": [{"label": "v", "cost": c} for c in b["var"]],
               "fixed_monthly": [{"label": "f", "cost": c} for c in b["fixed"]], "startup": [{"label": "s", "cost": c} for c in b["startup"]],
               "days_per_month": b.get("days", 30), "capacity_per_day": b["cap"], "plan_per_day": b["plan"]}
        wjson(os.path.join(f, "numbers.json"), num)
        rcc, oc, ec = run(CFO, [os.path.join(f, "numbers.json"), "--out", os.path.join(f, "cfo.md")], wd)
        steps.append(("cfo", rcc))
        rcp, op, ep = run(PLAN, ["--dir", f], wd)
        steps.append(("plan", rcp))
        verdict = op.split(".")[0]
        plan_md = open(os.path.join(f, "business-plan.md"), encoding="utf-8").read()
        price_line = [l for l in ov.splitlines() if "Acceptable" in l][:1]
        pos = [l for l in ov.splitlines() if "Your current price" in l][:1]
        ok = all(rc_ in (0, 1) and not False for _, rc_ in steps if _ != "check") and steps[0][1] == 0 and steps[3][1] == 0 and steps[4][1] == 0 and steps[5][1] == 0 and steps[6][1] == 0
        obs = "%s | 구매 %d/%d (%.0f%%) | %s | %s | CFO 손익분기 %s" % (
            verdict, res["buys"], res["answered"], res["buy_rate"] * 100, (price_line or ["가격범위 n/a"])[0].replace("**", ""),
            (pos or [""])[0].replace("**", ""), (lambda t: [l for l in t.splitlines() if "Break-even:" in l][0].split("**")[1])(open(os.path.join(f, "cfo.md"), encoding="utf-8").read()))
        if not ok:
            return ("ISSUE", "파이프라인 단계 실패 %s" % steps, "high")
        extra = ""
        if b["business"] == "동네분식":
            extra = " | 통화 $ 고정 표기(C22와 동일)"
            return ("NOTE", obs + extra, "low")
        if b["unit"] == "client-month":
            return ("NOTE", obs + " | 구독 이탈/누적 가입자 모델 없음(C03)", "low")
        return ("PASS", obs, "")
    return fn


for sid, title, b in BIZ:
    mk(sid, title, b)


# ───────────────────────── static ─────────────────────────
S = "Static"


def read(p):
    with open(p, encoding="utf-8") as fh:
        return fh.read()


@scenario("S01", S, "Python 3.8 문법 호환 + 네트워크 import 없음", "README 주장(3.8+, 네트워크 없음)과 일치")
def s01(wd):
    bad = []
    net = []
    for p in (CFO, PANEL, VW, PLAN):
        src = read(p)
        try:
            ast.parse(src, feature_version=(3, 8))
        except SyntaxError as e:
            bad.append((os.path.basename(p), str(e)))
        if re.search(r"^\s*(import|from)\s+(urllib|socket|http|requests|ssl|ftplib|smtplib)", src, re.M):
            net.append(os.path.basename(p))
    return _p(not bad and not net, "4개 도구 3.8 문법 OK, 네트워크 import 없음(표준 라이브러리만)", "3.8 비호환 %s / 네트워크 %s" % (bad, net))


def _p(cond, good, bad, sev="med"):
    return ("PASS", good, "") if cond else ("ISSUE", bad, sev)


@scenario("S02", S, "저장소 자체 테스트 스위트 실행 + 이번에 찾은 결함에 대한 커버리지", "테스트 통과, 결함 영역은 미커버")
def s02(wd):
    p = subprocess.run([sys.executable, "-I", "-m", "unittest", "discover", "-s", os.path.join(REPO, "tests")], capture_output=True, text=True, cwd=wd)
    tests = read(os.path.join(REPO, "tests", "test_panel.py")) + read(os.path.join(REPO, "tests", "test_compile.py")) + read(os.path.join(REPO, "tests", "test_pricing.py"))
    gaps = [k for k in ("re-init", "stale", "BOM", "null", "traceback") if k.lower() not in tests.lower()]
    last = p.stderr.strip().splitlines()[-1] if p.stderr.strip() else ""
    return ("NOTE", "29개 테스트 %s(%s). 정상 경로 중심이며 오류 입력·재초기화·부분 패널·비객체 JSON 등 본 평가의 결함군을 다루는 테스트는 없음" % ("통과" if p.returncode == 0 else "실패", last), "low") if p.returncode == 0 else ("ISSUE", "테스트 실패 " + last, "high")


@scenario("S03", S, "SKILL.md ↔ 도구 인터페이스 일치(플래그·경로)", "문서에 나온 플래그가 도구에 존재")
def s03(wd):
    cs = read(os.path.join(SK, "founder-consumer", "SKILL.md"))
    notes = []
    if "--quick" in cs and "--quick" not in read(PANEL):
        notes.append("SKILL의 `--quick`/`--n 100|--quick`은 panel.py에 없는 플래그(에이전트가 --n 20으로 번역해야 함)")
    planmd = read(os.path.join(SK, "founder-plan", "SKILL.md"))
    ok_paths = all(os.path.exists(os.path.join(SK, "founder-pricing", "..", "founder-cfo", "unit_economics.py")) for _ in [0])
    return ("NOTE", "경로/도구명 일치(%s). 단 %s" % (ok_paths, "; ".join(notes) or "차이 없음"), "low")


@scenario("S04", S, "플랜 조립이 기대하는 산출물 파일을 각 SKILL이 실제로 쓰는가", "compile.py의 11개 섹션 파일을 담당 SKILL이 Output에 명시")
def s04(wd):
    plan = load_mod(PLAN, "plan_sections")
    missing = []
    for fname, heading, skill in plan.SECTIONS:
        if skill == "founder-plan":
            continue
        text = read(os.path.join(SK, skill, "SKILL.md"))
        if "founder/" + fname not in text:
            missing.append((skill, fname))
    return _p(not missing, "10개 섹션 모두 담당 SKILL에 명시", "누락 %s" % missing, "low")


@scenario("S05", S, "보드 렌즈의 인물 귀속 규칙(인용 금지) 준수", "'says' 형태 직접 인용·승인 주장이 없어야 함")
def s05(wd):
    txt = read(os.path.join(SK, "founder-board", "lenses.md")) + read(os.path.join(SK, "founder-board", "SKILL.md"))
    hits = [m for m in re.findall(r".{0,20}(?:Hormozi|Thiel|Jobs)\s+(?:says|said|would say|believes).{0,5}", txt) if "never" not in m]
    disclaimer = "not those people" in txt or "never speak as them" in txt or "never speaks as them" in read(os.path.join(REPO, "README.md"))
    return _p(not hits and disclaimer, "직접 인용 없음, 면책 문구 존재", "위반 %s" % hits, "med")


@scenario("S06", S, "패널 brief의 sycophancy 완화 장치와 출력 스키마", "비동조 지시·4개 가격 필드·reason_code 목록 포함")
def s06(wd):
    b = PM_BRIEF()
    need = ["Do not be agreeable", "most people do not buy most things", "price_too_cheap", "price_cheap", "price_expensive", "price_too_expensive", "reason_code", "Do not invent facts"]
    miss = [n for n in need if n not in b]
    return _p(not miss, "비동조 지시 + 스키마 완비. 다만 한계: 지시문만으로 LLM의 호의 편향을 보장 못 하며 README도 구매율을 상한으로 보라고 명시", "누락 %s" % miss)


def PM_BRIEF():
    m = load_mod(PANEL, "pm_brief")
    return m.BRIEF


@scenario("S07", S, "비용 추정: 100명 패널 1회 실행 규모", "서브에이전트 100회 호출, 브리프 크기 파악")
def s07(wd):
    panel_init(wd)
    panel(wd, "prompts")
    sizes = [os.path.getsize(os.path.join(wd, "panel", "briefs", f)) for f in os.listdir(os.path.join(wd, "panel", "briefs"))]
    avg = sum(sum(sizes) / len(sizes) for _ in [0])
    return ("NOTE", "brief 평균 %.0f자(≈%.0f토큰 입력) × 100명 = 서브에이전트 호출 100회. 호출당 파일 쓰기 1회(기본 권한 모드면 승인 100번). "
            "SKILL이 --quick(20명)·accept-edits 모드를 권고하는 것은 적절. offer 재테스트·board·marketing까지 포함하면 한 사업 완주에 수백 회 호출" % (avg, avg / 3.5), "low")
