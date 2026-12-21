"""Shared helpers for the founder-skill 100-scenario evaluation harness."""
import importlib.util
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile

REPO = os.environ["FOUNDER_SKILL_REPO"]  # founder-skill 클론 경로 (필수)
SK = os.path.join(REPO, "skills")
CFO = os.path.join(SK, "founder-cfo", "unit_economics.py")
PANEL = os.path.join(SK, "founder-consumer", "panel.py")
VW = os.path.join(SK, "founder-pricing", "van_westendorp.py")
PLAN = os.path.join(SK, "founder-plan", "compile.py")
CUST_EX = os.path.join(SK, "founder-consumer", "customer.example.json")
PITCH_EX = os.path.join(SK, "founder-consumer", "pitch.example.md")
CFO_EX = os.path.join(SK, "founder-cfo", "example.json")

REGISTRY = []  # (id, category, title, expected, fn)


def scenario(sid, cat, title, expected):
    def deco(fn):
        REGISTRY.append((sid, cat, title, expected, fn))
        return fn
    return deco


def load_mod(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def run(script, args, cwd, stdin=None):
    p = subprocess.run([sys.executable, "-I", script] + list(args), cwd=cwd, capture_output=True,
                       text=True, input=stdin, timeout=120)
    return p.returncode, p.stdout, p.stderr


def crashed(err):
    return "Traceback (most recent call last)" in err


def last_line(err):
    ls = [l for l in err.strip().splitlines() if l.strip()]
    return ls[-1] if ls else ""


def wjson(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)


def wtext(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def rjson(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def spec(**kw):
    base = {"business": "T", "unit": "unit", "price": 10.0,
            "variable": [{"label": "cogs", "cost": 4.0}],
            "fixed_monthly": [{"label": "rent", "cost": 3000}],
            "startup": [{"label": "setup", "cost": 6000}],
            "days_per_month": 30, "plan_per_day": 50}
    base.update(kw)
    return base


def cfo_run(wd, s, *args):
    p = os.path.join(wd, "numbers.json")
    if isinstance(s, (dict, list)):
        wjson(p, s)
    else:
        wtext(p, s)
    return run(CFO, [p] + list(args), wd)


def cfo_json(wd, s, *args):
    rc, out, err = cfo_run(wd, s, "--json", *args)
    return rc, (json.loads(out) if rc == 0 and out.strip().startswith("{") else None), err


def panel_init(wd, customer=None, pitch=None, n=100, seed=7, extra=()):
    c = os.path.join(wd, "customer.json")
    p = os.path.join(wd, "pitch.md")
    if customer is None:
        shutil.copy(CUST_EX, c)
    elif isinstance(customer, str):
        wtext(c, customer)
    else:
        wjson(c, customer)
    if pitch is None:
        shutil.copy(PITCH_EX, p)
    else:
        wtext(p, pitch)
    args = ["--dir", os.path.join(wd, "panel"), "init", "--customer", c, "--pitch", p, "--n", str(n)]
    if seed is not None:
        args += ["--seed", str(seed)]
    return run(PANEL, args + list(extra), wd)


def panel(wd, *args, stdin=None):
    return run(PANEL, ["--dir", os.path.join(wd, "panel")] + list(args), wd, stdin=stdin)


def personas(wd):
    return rjson(os.path.join(wd, "panel", "personas.json"))


def synth_answers(wd, price, rng, wtp_ref=None, engage=0.85, only=None):
    """SYNTHETIC buyers. Rule-based, NOT an LLM. Used only to exercise the tool chain."""
    cards = personas(wd)
    wtp_ref = wtp_ref or price
    med_income = sorted(c["income"] for c in cards)[len(cards) // 2]
    adir = os.path.join(wd, "panel", "answers")
    os.makedirs(adir, exist_ok=True)
    for c in (cards if only is None else cards[:only]):
        wtp = wtp_ref * (c["income"] / med_income) ** 0.5 * rng.lognormvariate(0, 0.25)
        buys = price <= wtp * rng.uniform(0.85, 1.25) and rng.random() < engage
        tc, ch, ex, te = wtp * 0.35, wtp * 0.65, wtp * 1.0, wtp * 1.45
        j = lambda v: round(v * rng.uniform(0.92, 1.08), 2)
        a = [j(tc), j(ch), j(ex), j(te)]
        a.sort()
        if buys:
            rc = rng.choice(["habit", "need", "quality", "convenience", "values"])
            why = "It fits my routine."
        else:
            rc = "price" if price > wtp else rng.choice(["trust", "habit", "timing", "other"])
            why = "Not for me right now at this price." if rc == "price" else "I would stick with what I know."
        wjson(os.path.join(adir, c["id"] + ".json"), {
            "id": c["id"], "buys": buys, "purchases_first_month": (rng.randint(1, 12) if buys else 0),
            "reason_code": rc, "reason": why, "objection": c["objection"],
            "would_change_my_mind": "" if buys else "A lower price or a free sample.",
            "price_too_cheap": a[0], "price_cheap": a[1], "price_expensive": a[2], "price_too_expensive": a[3]})


def fmt_rc(rc, out, err, n=300):
    s = "rc=%s" % rc
    if crashed(err):
        s += " CRASH(%s)" % last_line(err)
    elif err.strip():
        s += " stderr=%r" % err.strip()[:n]
    if out.strip():
        s += " out=%r" % out.strip().replace("\n", " | ")[:n]
    return s
