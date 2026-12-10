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
# warn 결정을 오탐·미탐 비율의 어느 분모에 넣을지(#338). ARG 가 정하지 않고 팀이 고른다. 기본 both 는 예전 동작(양쪽 모두)
WARN_COUNTS_AS = ("both", "blocked", "passed", "by_approval")


def record_from_gate(doc: dict, at: dt.datetime | None, overridden: bool = False, outcome: str | None = None, mode: str | None = None) -> dict:
    """`arg gate --out` JSON or an API decision row. Only enforced reasons explain the decision."""
    if doc.get("decision") not in DECISIONS:
        raise StatsError("decision 이 pass/warn/fail/not_ready 가 아니다")
    reasons = [r for r in doc.get("reasons") or [] if r.get("enforced", True)]
    pinfo = doc.get("policy") or {}
    versions = (doc.get("comparison") or {}).get("versions") or {}      # `arg ci-gate --out` shape
    return {"kind": "gate", "decision": doc["decision"], "at": at, "overridden": overridden, "outcome": outcome, "mode": mode or doc.get("mode") or "enforce",
            "reasons": [(r.get("severity"), r.get("rule")) for r in reasons], "not_run": [],
            "requires_approval": bool(doc.get("requires_approval")),
            # 정책 버전 구분(#338): 해석된 정책 지문이 있으면 그것, 없으면 이름@version
            "policy_key": pinfo.get("digest") or (f"{pinfo['name']}@v{pinfo.get('version', 1)}" if pinfo.get("name") else None),
            "dataset_key": doc.get("dataset_digest") or versions.get("dataset_digest"),
            "template_key": _template_key(pinfo.get("checks"))}


def _template_key(checks) -> str | None:
    """Evaluation template versions used by one decision. `checks` comes from an uploaded spec, so its shape is not trusted."""
    if not isinstance(checks, list):
        return None
    return ", ".join(sorted(f"{c.get('name')}@{str(c.get('digest'))[:8]}" for c in checks if isinstance(c, dict))) or None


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


def summarize(records: list[dict], since: dt.datetime | None = None, until: dt.datetime | None = None,
              warn_counts_as: str = "both") -> dict:
    if warn_counts_as not in WARN_COUNTS_AS:
        raise StatsError(f"warn_counts_as 는 {WARN_COUNTS_AS} 중 하나")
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
        # 실제로 병합을 막은 비율(#348): enforce 결정 중 fail+not_ready, 그리고 승인 대기 warn(#329)은 따로 센다.
        # blocked_ratio 는 결정 값 기준이라 observe 기간에는 실제 차단 비율이 아니다
        "enforced_blocked": _enforced_blocked(rows),
        "awaiting_approval": sum(1 for r in rows if r.get("mode", "enforce") == "enforce" and r["decision"] == "warn" and r.get("requires_approval")),
        "by_policy": _split(rows, "policy_key", "(정책 정보 없음)"),
        "by_template": _split(rows, "template_key", "(평가 템플릿 없음)"),
        "by_dataset": _split(rows, "dataset_key", "(데이터셋 정보 없음)"),
        **_outcomes(rows, warn_counts_as),
    }


def _split(rows: list[dict], key: str, missing: str) -> dict:
    return dict(collections.Counter(r.get(key) or missing for r in rows if r["kind"] == "gate"))


def _enforced_blocked(rows: list[dict]) -> float | None:
    enf = [r for r in rows if r["kind"] == "gate" and r.get("mode", "enforce") == "enforce"]
    return (sum(1 for r in enf if r["decision"] in ("fail", "not_ready")) / len(enf)) if enf else None


def _warn_side(r: dict, how: str) -> set:
    if r["decision"] != "warn":
        return {"blocked"} if r["decision"] in ("fail", "not_ready") else {"passed"}
    if how == "both":
        return {"blocked", "passed"}
    if how == "by_approval":                      # 승인을 기다린 warn 은 막은 것, 그냥 통과한 warn 은 통과시킨 것
        return {"blocked"} if r.get("requires_approval") else {"passed"}
    return {how}


def _outcomes(rows: list[dict], warn_counts_as: str = "both") -> dict:
    """사람이 붙인 오탐·미탐(#183). 비율의 분모는 '표시된' 결정이다(표시 안 된 결정은 모름이지 정답이 아니다).
    warn 을 어느 분모에 넣을지는 warn_counts_as(팀이 정함)를 따른다(#338). 관찰 모드 결정은 비율에 넣지 않는다."""
    c = collections.Counter(r.get("outcome") for r in rows if r.get("outcome"))
    # observe decisions never blocked a merge, so they belong in neither denominator
    rated = [r for r in rows if r.get("outcome") and r.get("mode", "enforce") != "observe"]
    blocked = [r for r in rated if "blocked" in _warn_side(r, warn_counts_as)]
    passed = [r for r in rated if "passed" in _warn_side(r, warn_counts_as)]
    fp = sum(1 for r in blocked if r["outcome"] == "false_positive")
    fn = sum(1 for r in passed if r["outcome"] == "false_negative")
    return {"outcomes": {o: c.get(o, 0) for o in OUTCOMES}, "marked": sum(c.values()), "unmarked": len(rows) - sum(c.values()),
            "false_positive_rate": (fp / len(blocked)) if blocked else None,
            "false_negative_rate": (fn / len(passed)) if passed else None,
            "rate_denominators": {"blocked": len(blocked), "passed": len(passed), "warn_counts_as": warn_counts_as,
                                  "observe_excluded": sum(c.values()) - len(rated)}}


def markdown(s: dict) -> str:
    if not s["n"]:
        return "기간 안의 판정이 없다."
    pct = lambda x: "—" if x is None else f"{x:.0%}"
    head = f"판정 {s['n']}건 · 차단(fail+not_ready) {pct(s['blocked_ratio'])} · 예외 승인 {s['overridden']}건"
    if s.get("by_mode", {}).get("observe"):
        # observe 기간에는 위 비율이 결정 값 기준이라 실제 차단이 아니다(#348). 실제 차단은 enforce 결정으로만 센다
        head = f"판정 {s['n']}건 · 결정 기준 fail+not_ready {pct(s['blocked_ratio'])} · 실제 차단(enforce 결정 기준) {pct(s.get('enforced_blocked'))} · 예외 승인 {s['overridden']}건"
    L = [head, "",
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
    for key, what in (("by_policy", "정책 버전이"), ("by_template", "평가 템플릿 버전이"), ("by_dataset", "데이터셋 지문이")):
        mix = s.get(key) or {}
        if len(mix) > 1:
            L += ["", f"**주의: 기간 안에 {what} {len(mix)}개 섞여 있다**(" + ", ".join(f"`{k}` {v}건" for k, v in mix.items())
                  + "). 비율을 나눠 보려면 기간을 나누거나 결과 파일을 같은 것끼리 모아 다시 집계한다"]
    if s.get("rate_denominators"):
        d = s["rate_denominators"]
        observed = f". 관찰 모드 표시 {d['observe_excluded']}건은 비율에서 뺐다" if d.get("observe_excluded") else ""
        L += ["", f"_오탐·미탐 분모: 막은 결정 {d['blocked']}건, 통과시킨 결정 {d['passed']}건(warn 처리: `{d['warn_counts_as']}`, 팀이 정한 기준){observed}_"]
    if s["not_run"]:
        L += ["", "**실행하지 못한 점검(not_run, 통과 아님)**", ""] + [f"- `{k}` {v}건" for k, v in s["not_run"].items()]
    return "\n".join(L)
