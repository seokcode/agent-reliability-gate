"""Gate operating metrics, stage 1 (#169): decision ratios and not_ready / fail / not_run reasons over a period.

A fail-closed gate that is red too often gets removed from required checks. These counts show how often it blocks
and why, so a team can fix the cause (approve a dataset, register a price) instead of disabling the gate.
Pure functions over records; the CLI reads result files, the API reads release_decisions rows.
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import pathlib

DECISIONS = ("pass", "warn", "fail", "not_ready")


class StatsError(ValueError):
    pass


OUTCOMES = ("correct", "false_positive", "false_negative")


MODES = ("enforce", "observe")


def record_from_gate(doc: dict, at: dt.datetime | None, overridden: bool = False, outcome: str | None = None, mode: str | None = None) -> dict:
    """`arg gate --out` JSON or an API decision row. Only enforced reasons explain the decision."""
    if doc.get("decision") not in DECISIONS:
        raise StatsError("decision 이 pass/warn/fail/not_ready 가 아니다")
    reasons = [r for r in doc.get("reasons") or [] if r.get("enforced", True)]
    return {"kind": "gate", "decision": doc["decision"], "at": at, "overridden": overridden, "outcome": outcome, "mode": mode or doc.get("mode") or "enforce",
            "reasons": [(r.get("severity"), r.get("rule")) for r in reasons], "not_run": []}


def record_from_pr_check(doc: dict, at: dt.datetime | None) -> dict:
    """`arg pr-check --out` JSON. not_run items are not passes; they are counted by item id."""
    if doc.get("decision") not in DECISIONS:
        raise StatsError("decision 이 pass/warn/fail/not_ready 가 아니다")
    items = doc.get("items") or []
    reasons = [(it.get("severity"), it.get("id")) for it in items if it.get("status") == "fail"]
    not_run = [it.get("id") for it in items if it.get("status") == "not_run"]
    return {"kind": "pr_check", "decision": doc["decision"], "at": at, "overridden": False, "reasons": reasons, "not_run": not_run}


def load_file(path: str | pathlib.Path) -> dict:
    p = pathlib.Path(path)
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise StatsError(f"{p}: JSON 을 읽지 못했다: {e}") from None
    at = dt.datetime.fromtimestamp(p.stat().st_mtime, dt.timezone.utc)
    if "checklist" in doc and "items" in doc:
        return record_from_pr_check(doc, at)
    return record_from_gate(doc, at)


def _in(rec, since, until):
    t = rec["at"]
    if since is None and until is None:
        return True
    if t is None:
        return False
    return (since is None or t >= since) and (until is None or t < until)


def summarize(records: list[dict], since: dt.datetime | None = None, until: dt.datetime | None = None) -> dict:
    rows = [r for r in records if _in(r, since, until)]
    n = len(rows)
    by_decision = collections.Counter(r["decision"] for r in rows)
    reasons = {"not_ready": collections.Counter(), "fail": collections.Counter(), "warn": collections.Counter()}
    not_run = collections.Counter()
    for r in rows:
        for sev, rule in r["reasons"]:
            if sev in reasons:
                reasons[sev][rule or "(규칙 없음)"] += 1
        not_run.update(x for x in r["not_run"] if x)
    return {
        "n": n,
        "decisions": {d: by_decision.get(d, 0) for d in DECISIONS},
        "ratios": {d: (by_decision.get(d, 0) / n if n else None) for d in DECISIONS},
        "blocked_ratio": ((by_decision.get("fail", 0) + by_decision.get("not_ready", 0)) / n) if n else None,
        "overridden": sum(1 for r in rows if r["overridden"]),
        "reasons": {k: dict(v.most_common()) for k, v in reasons.items()},
        "not_run": dict(not_run.most_common()),
        "by_kind": dict(collections.Counter(r["kind"] for r in rows)),
        "by_mode": dict(collections.Counter(r.get("mode", "enforce") for r in rows if r["kind"] == "gate")),
        # observe 기간에 enforce 였다면 막혔을 결정(fail + not_ready). 관찰만 하던 결정이 얼마나 막았을지 보여 준다
        "observed_would_block": sum(1 for r in rows if r.get("mode") == "observe" and r["decision"] in ("fail", "not_ready")),
        **_outcomes(rows),
    }


def _outcomes(rows: list[dict]) -> dict:
    """사람이 붙인 오탐·미탐(#183). 비율의 분모는 '표시된' 결정이다(표시 안 된 결정은 모름이지 정답이 아니다)."""
    c = collections.Counter(r.get("outcome") for r in rows if r.get("outcome"))
    blocked = [r for r in rows if r["decision"] in ("fail", "not_ready", "warn") and r.get("outcome")]
    passed = [r for r in rows if r["decision"] in ("pass", "warn") and r.get("outcome")]
    fp = sum(1 for r in blocked if r["outcome"] == "false_positive")
    fn = sum(1 for r in passed if r["outcome"] == "false_negative")
    return {"outcomes": {o: c.get(o, 0) for o in OUTCOMES}, "marked": sum(c.values()), "unmarked": len(rows) - sum(c.values()),
            "false_positive_rate": (fp / len(blocked)) if blocked else None,
            "false_negative_rate": (fn / len(passed)) if passed else None}


def markdown(s: dict) -> str:
    if not s["n"]:
        return "기간 안의 판정이 없다."
    pct = lambda x: "—" if x is None else f"{x:.0%}"
    L = [f"판정 {s['n']}건 · 차단(fail+not_ready) {pct(s['blocked_ratio'])} · 예외 승인 {s['overridden']}건", "",
         "| 결정 | 건수 | 비율 |", "|---|---|---|"]
    L += [f"| {d} | {s['decisions'][d]} | {pct(s['ratios'][d])} |" for d in DECISIONS]
    for sev, title in (("not_ready", "not_ready 사유"), ("fail", "fail 사유"), ("warn", "warn 사유")):
        if s["reasons"][sev]:
            L += ["", f"**{title}**", ""] + [f"- `{k}` {v}건" for k, v in s["reasons"][sev].items()]
    if s.get("marked"):
        L += ["", f"**사람이 붙인 결과**(표시 {s['marked']}건, 미표시 {s['unmarked']}건): 오탐 {s['outcomes']['false_positive']}건"
                  f"(막거나 경고한 표시 건 중 {pct(s['false_positive_rate'])}), 미탐 {s['outcomes']['false_negative']}건"
                  f"(통과 표시 건 중 {pct(s['false_negative_rate'])})"]
    if s.get("by_mode", {}).get("observe"):
        L += ["", f"관찰 모드 결정 {s['by_mode']['observe']}건(병합을 막지 않음). 그중 enforce 였다면 막혔을 결정 {s['observed_would_block']}건"]
    if s["not_run"]:
        L += ["", "**실행하지 못한 점검(not_run, 통과 아님)**", ""] + [f"- `{k}` {v}건" for k, v in s["not_run"].items()]
    return "\n".join(L)
