"""SARIF 2.1.0 어댑터(#171) — CodeQL·Semgrep 등 SARIF 를 내는 모든 도구의 결과를 읽어, base/head 의 **변화**로 판정한다.

`vulnscan`(Trivy)·`zapdiff`(ZAP)와 같은 구조다: 스캐너는 ARG 에 들어 있지 않고, 이미 만든 보고서를 읽는다. 모르면 통과시키지 않는다.

공통 not_ready 규칙(docs/adapters.md)
- 도구 이름·버전이 base 와 head 에서 다르다(규칙 집합이 달라 건수가 달라진다).
- 어떤 run 이든 `invocations[].executionSuccessful == false` 이거나 `toolExecutionNotifications` 에 level=error 가 있다(스캔이 실패했거나 일부만 했다).
  Semgrep 1.185.0 은 규칙 파일이 없어도 종료 코드 0, `executionSuccessful: true`, `results: []` 로 "깨끗한" SARIF 를 낸다. 오류는 notification 에만 남는다(docs/reliability-signal-demo.md).
- run 이 없거나, run 에 `results` 배열이 없다(결과를 못 봤다). `results: []` 는 "깨끗함"이지만 키 자체가 없으면 "모름"이다.

한계
- 같은 지적인지는 (규칙 id, 파일, 시작 줄, 메시지 해시)로 본다. 코드가 위아래로 밀리면 줄이 바뀌어 새/없어짐으로 잡힌다.
  이를 줄이려고 (규칙 id, 파일, 메시지 해시)가 같은 새/없어짐 쌍은 "이동"으로 보고 변화에서 뺀다(개수는 따로 보여 준다).
- 스캔 범위(본 파일 수)는 SARIF 에 표준 필드가 없어 비교하지 않는다. 같은 설정으로 돌리는 것은 사용자 몫이다.
- 메시지 본문은 해시와 짧은 발췌만 보관한다(코드 조각이 보고서에 길게 따라가지 않게).
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
from collections import Counter
from typing import Any

LEVELS = ("UNKNOWN", "ERROR", "WARNING", "NOTE", "NONE")
RISK = {"UNKNOWN": 4, "ERROR": 3, "WARNING": 2, "NOTE": 1, "NONE": 0}   # UNKNOWN: 규칙을 찾지 못해 수준을 모름 -> 새로 생기면 not_ready
SARIF_VERSION = "2.1.0"
_WS = re.compile(r"\s+")


class SarifError(ValueError):
    pass


def _msg_hash(text: str) -> str:
    return hashlib.sha1(_WS.sub(" ", text or "").strip().encode("utf-8")).hexdigest()[:12]


def _norm_path(uri: str) -> str:
    u = (uri or "").replace("\\", "/")
    if u.startswith("file://"):
        u = u[len("file://"):]
    while u.startswith("./"):
        u = u[2:]
    return u


UNKNOWN = "UNKNOWN"


def _rule_for(res: dict, rules: dict) -> dict | None:
    """결과가 가리키는 규칙. CodeQL 처럼 규칙이 tool.extensions[].rules 에 있고 결과가 rule.index/toolComponent 로 가리키는 경우도 찾는다."""
    ref = res.get("rule") if isinstance(res.get("rule"), dict) else {}
    comp = ref.get("toolComponent") if isinstance(ref.get("toolComponent"), dict) else {}
    idx, cidx = ref.get("index"), comp.get("index")
    if isinstance(idx, int):
        hit = rules["by_index"].get(("ext", cidx, idx) if isinstance(cidx, int) else ("driver", None, idx))
        if hit is not None:
            return hit
    rid = str(res.get("ruleId") or ref.get("id") or "")
    return rules["by_id"].get(rid)


def _level(res: dict, rules: dict) -> str:
    """result.level > 규칙 defaultConfiguration.level > SARIF 기본값 warning. 규칙을 찾지 못하면 UNKNOWN(낮은 쪽으로 가정하지 않는다)."""
    if res.get("level"):
        lv = str(res["level"]).upper()
        return lv if lv in RISK else UNKNOWN
    rule = _rule_for(res, rules)
    if rule is None:
        return UNKNOWN if rules["by_id"] or rules["by_index"] or res.get("rule") else "WARNING"
    lv = str(((rule.get("defaultConfiguration") or {}).get("level")) or "warning").upper()
    return lv if lv in RISK else UNKNOWN


def _location(res: dict) -> tuple[str, int]:
    locs = res.get("locations") or []
    pl = (locs[0] if locs and isinstance(locs[0], dict) else {}).get("physicalLocation") or {}
    uri = _norm_path((pl.get("artifactLocation") or {}).get("uri") or "")
    line = (pl.get("region") or {}).get("startLine")
    return uri, int(line) if isinstance(line, int) else 0


def _run_rules(run: dict) -> dict:
    """driver.rules 와 extensions[].rules 를 id 와 (위치, 확장 번호, 순번)으로 색인한다."""
    tool = run.get("tool") or {}
    by_id, by_index = {}, {}
    for i, r in enumerate((tool.get("driver") or {}).get("rules") or []):
        if isinstance(r, dict):
            by_index[("driver", None, i)] = r
            if r.get("id"):
                by_id.setdefault(str(r["id"]), r)
    for c, ext in enumerate(tool.get("extensions") or []):
        for i, r in enumerate((ext or {}).get("rules") or [] if isinstance(ext, dict) else []):
            if isinstance(r, dict):
                by_index[("ext", c, i)] = r
                if r.get("id"):
                    by_id.setdefault(str(r["id"]), r)
    return {"by_id": by_id, "by_index": by_index}


# ------------------------------------------------------------------ 보고서 읽기
def load_report(src: Any) -> dict:
    """SARIF 2.1.0 -> 정규화한 dict. src 는 경로 또는 이미 읽은 dict. SARIF 가 아니면 SarifError."""
    if isinstance(src, (str, pathlib.Path)):
        try:
            d = json.loads(pathlib.Path(src).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise SarifError(f"보고서를 읽을 수 없다: {src} ({e})") from None
    else:
        d = src
    if not isinstance(d, dict) or not isinstance(d.get("runs"), list):
        raise SarifError("SARIF 가 아니다(최상위 객체에 runs[] 가 필요하다)")
    if d.get("version") != SARIF_VERSION:
        raise SarifError(f"SARIF {SARIF_VERSION} 만 지원한다(version={d.get('version')!r})")
    findings, tools, problems, notes, missing = [], [], [], [], 0
    for i, run in enumerate(d["runs"]):
        driver = ((run or {}).get("tool") or {}).get("driver") if isinstance(run, dict) else None
        if not isinstance(driver, dict) or not driver.get("name"):
            raise SarifError(f"runs[{i}].tool.driver.name 이 없다 — SARIF 형식이 아니다")
        tools.append((str(driver["name"]), str(driver.get("semanticVersion") or driver.get("version") or "")))
        if not run.get("invocations"):
            notes.append(f"runs[{i}] 에 invocations 가 없어 실행 성공 여부를 알 수 없다(결과만으로 판단)")
        for inv in run.get("invocations") or []:
            if isinstance(inv, dict) and inv.get("executionSuccessful") is False:
                problems.append(f"runs[{i}] 의 invocation 이 실패로 기록됨(executionSuccessful=false)")
            for n in (inv.get("toolExecutionNotifications") or []) if isinstance(inv, dict) else []:
                if isinstance(n, dict) and str(n.get("level") or "").lower() == "error":
                    problems.append(f"runs[{i}] 도구가 실행 오류를 알렸다(toolExecutionNotifications level=error): {str((n.get('message') or {}).get('text') or '')[:100]}")
        if not isinstance(run.get("results"), list):
            missing += 1
            continue
        rules = _run_rules(run)
        for r in run["results"]:
            if not isinstance(r, dict):
                continue
            file, line = _location(r)
            text = str((r.get("message") or {}).get("text") or "")
            findings.append({"rule": str(r.get("ruleId") or (r.get("rule") or {}).get("id") or ""), "level": _level(r, rules), "file": file, "line": line,
                             "msg_hash": _msg_hash(text), "message": _WS.sub(" ", text).strip()[:160]})
    names = sorted({t[0] for t in tools})
    pairs = sorted({f"{n}@{v}" for n, v in tools})          # run 이 여럿이면 도구별 버전 짝을 유지한다
    return {"scanner": {"name": "+".join(names), "version": "+".join(pairs) or None}, "runs": len(d["runs"]), "runs_without_results": missing,
            "execution_problems": problems, "notes": notes, "findings": findings}


def _key(f: dict) -> tuple:
    return (f["rule"], f["file"], f["line"], f["msg_hash"], f["level"])     # 같은 자리라도 수준이 오르면 새 지적이다


def _loose(f: dict) -> tuple:
    return (f["rule"], f["file"], f["msg_hash"], f["level"])


def summarize(findings: list[dict]) -> dict:
    return {"total": len(findings), "by_level": {lv: sum(1 for f in findings if f["level"] == lv) for lv in LEVELS}}


# ------------------------------------------------------------------ 비교·판정
def compare(base: dict, head: dict, fail_on: str = "ERROR", warn_on: str = "WARNING", allow_drift: bool = False) -> dict:
    for name, val in (("fail_on", fail_on), ("warn_on", warn_on)):
        if val not in RISK or val in ("NONE", "UNKNOWN"):
            raise SarifError(f"{name} 은 ERROR·WARNING·NOTE 중 하나")
    blockers: list[str] = []
    notes: list[str] = []
    drift: list[str] = []

    for side, rep in (("base", base), ("head", head)):
        if not rep["runs"]:
            blockers.append(f"{side} 에 run 이 없다")
        if rep["runs_without_results"]:
            blockers.append(f"{side} 의 run {rep['runs_without_results']}개에 results 가 없다")
        blockers += [f"{side}: {p}" for p in rep["execution_problems"]]
        notes += [f"{side}: {n}" for n in rep["notes"]]
    if base["scanner"]["name"] != head["scanner"]["name"]:
        drift.append(f"도구가 다르다({base['scanner']['name']} vs {head['scanner']['name']})")
    elif base["scanner"]["version"] != head["scanner"]["version"]:
        drift.append(f"도구 버전이 다르다({base['scanner']['version']} vs {head['scanner']['version']}) — 규칙 집합이 달라 건수가 달라질 수 있다")
    if drift:
        notes += drift
        if allow_drift:
            notes.append("--allow-drift: 도구 이름·버전 불일치를 차단 사유로 보지 않고 주의로만 표시했다(실패·결과 없음은 계속 차단)")
        else:
            blockers += [f"도구 불일치: {x}" for x in drift]

    bk, hk = Counter(_key(f) for f in base["findings"]), Counter(_key(f) for f in head["findings"])
    first_b, first_h = {}, {}
    for f in base["findings"]:
        first_b.setdefault(_key(f), f)
    for f in head["findings"]:
        first_h.setdefault(_key(f), f)
    new = [first_h[k] for k in sorted((hk - bk).keys()) for _ in range((hk - bk)[k])]
    fixed = [first_b[k] for k in sorted((bk - hk).keys()) for _ in range((bk - hk)[k])]
    unchanged = sum((bk & hk).values())
    # 줄만 밀린 지적은 이동으로 본다: (규칙, 파일, 메시지 해시)가 같은 새/없어짐을 하나씩 짝지어 뺀다
    pool = Counter(_loose(f) for f in fixed)
    new_f, moved = [], 0
    for f in new:
        if pool[_loose(f)] > 0:
            pool[_loose(f)] -= 1
            moved += 1
        else:
            new_f.append(f)
    used = Counter(_loose(f) for f in new) - Counter(_loose(f) for f in new_f)
    fixed_f = []
    for f in fixed:
        if used[_loose(f)] > 0:
            used[_loose(f)] -= 1
        else:
            fixed_f.append(f)
    order = lambda f: (-RISK[f["level"]], f["rule"], f["file"], f["line"])
    new_f.sort(key=order)
    fixed_f.sort(key=order)
    cnt = lambda xs: {lv: sum(1 for f in xs if f["level"] == lv) for lv in LEVELS}
    n_ge = lambda lv: sum(1 for f in new_f if RISK[f["level"]] >= RISK[lv])

    unknown_new = sum(1 for f in new_f if f["level"] == "UNKNOWN")
    if unknown_new:
        blockers.append(f"수준을 알 수 없는 새 지적 {unknown_new}건 — 결과가 가리키는 규칙을 찾지 못했다(낮은 수준으로 가정하지 않는다)")
    if blockers:
        decision = "not_ready"
    elif n_ge(fail_on):
        decision = "fail"
    elif n_ge(warn_on):
        decision = "warn"
    else:
        decision = "pass"
    reasons = []
    if n_ge(fail_on):
        reasons.append(f"{fail_on} 이상의 새 지적 {n_ge(fail_on)}건")
    elif n_ge(warn_on):
        reasons.append(f"{warn_on} 이상의 새 지적 {n_ge(warn_on)}건")
    reasons += [f"점검 불가: {b}" for b in blockers]
    return {"schema_version": "0.1-draft", "adapter": "sarif", "decision": decision, "reasons": reasons,
            "policy": {"fail_on": fail_on, "warn_on": warn_on},
            "base": {"summary": summarize(base["findings"]), "scanner": base["scanner"]}, "head": {"summary": summarize(head["findings"]), "scanner": head["scanner"]},
            "delta": {"new": new_f, "resolved": fixed_f, "unchanged_count": unchanged, "moved_count": moved,
                      "new_by_severity": cnt(new_f), "resolved_by_severity": cnt(fixed_f)},
            "comparability": {"ok": not blockers, "notes": notes}}


def markdown(res: dict, max_rows: int = 8) -> str:
    d, b, h = res["delta"], res["base"]["summary"], res["head"]["summary"]
    tag = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "not_ready": "NOT READY"}[res["decision"]]
    p = res["policy"]
    L = ["**Agent Reliability Gate · 정적 분석(SARIF) 변화**", "",
         f"**판정 {tag}** · 정책: {p['fail_on']} 이상 새 지적이면 FAIL, {p['warn_on']} 이상이면 WARN", "",
         "| 수준 | base | head | 새로 생김 | 없어짐 |", "|---|---|---|---|---|"]
    for lv in LEVELS:
        row = (b["by_level"][lv], h["by_level"][lv], d["new_by_severity"][lv], d["resolved_by_severity"][lv])
        if any(row):
            L.append(f"| {lv} | " + " | ".join(str(x) for x in row) + " |")
    L.append(f"| 합계 | {b['total']} | {h['total']} | {len(d['new'])} | {len(d['resolved'])} |")
    L += ["", f"변화 없음 {d['unchanged_count']}건 · 줄만 이동 {d['moved_count']}건"]
    if d["new"]:
        L += ["", "**새로 생긴 지적**"] + [f"- [{f['level']}] `{f['rule']}` — `{f['file']}:{f['line']}`" for f in d["new"][:max_rows]]
        if len(d["new"]) > max_rows:
            L.append(f"- … 외 {len(d['new']) - max_rows}건")
    if res["reasons"]:
        L += ["", "**사유**"] + [f"- {r}" for r in res["reasons"]]
    if res["comparability"]["notes"]:
        L += ["", "**주의(스캐너가 보지 못했거나 비교가 어려운 것)**"] + [f"- {n}" for n in res["comparability"]["notes"]]
    L += ["", "_도구가 찾은 것만 봅니다. **새 지적이 없다는 것이 안전을 뜻하지 않습니다.**_"]
    return "\n".join(L)
