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


def record_from_gate(doc: dict, at: dt.datetime | None, overridden: bool = False) -> dict:
    """`arg gate --out` JSON or an API decision row. Only enforced reasons explain the decision."""
    if doc.get("decision") not in DECISIONS:
        raise StatsError("decision 이 pass/warn/fail/not_ready 가 아니다")
    reasons = [r for r in doc.get("reasons") or [] if r.get("enforced", True)]
    return {"kind": "gate", "decision": doc["decision"], "at": at, "overridden": overridden,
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
    }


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
    if s["not_run"]:
        L += ["", "**실행하지 못한 점검(not_run, 통과 아님)**", ""] + [f"- `{k}` {v}건" for k, v in s["not_run"].items()]
    return "\n".join(L)
