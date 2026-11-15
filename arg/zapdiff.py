"""웹 점검 스캐너 어댑터(T1) — OWASP ZAP 이 낸 JSON 보고서(traditional-json)를 읽어 정규화하고, base/head 의 **변화**로 판정한다(프로토타입).

왜 이렇게 하는가
- 웹 취약점 탐지는 ZAP 같은 성숙한 도구가 훨씬 넓게 본다(2026-11-15 실측: reports/11). ARG 가 탐지 규칙을 직접 키우는 것은 비효율이라, ZAP 은 외부 도구로 두고
  ARG 는 **PR 이 만든 변화**만 판정한다. `vulnscan`(Trivy 어댑터)과 같은 구조다: 스캐너는 ARG 에 들어 있지 않고, 이미 만든 보고서를 읽는다.
- 판정 대상은 점수가 아니라 변화다: **새로 생긴 지적**(위험도별), 없어진 지적. 이미 있던 지적("기존 결함")은 PR 책임이 아니므로 개수만 따로 보여 준다.
- **스캐너가 무엇을 보지 못했는지**를 판정에 반영한다(모르면 통과시키지 않는다): ZAP 버전이 다르거나, 점검 대상(site)이 다르거나, head 의 점검 범위(발견한 endpoint 수)가
  base 보다 크게 줄었으면 `not_ready`. (범위가 줄면 "새 지적 없음"이 "안전"이 아니라 "덜 봤다"일 수 있다.)
- 잡음 필터: 위험도 문턱(`fail_on`, `warn_on`), 신뢰도 문턱(`min_confidence`), 사유·만료일이 있는 무시 목록(`ignore`). 만료된 항목은 더 이상 무시하지 않는다.

한계
- 입력은 ZAP `traditional-json` 한 가지다(Automation Framework 의 report 잡 또는 zap-baseline.py/zap-full-scan.py 의 `-J`). 다른 형식은 `load_report` 한 곳만 고치면 된다.
- 같은 취약점도 점검 깊이(수동만/능동 포함, spider 시간)가 다르면 건수가 달라진다. 이 모듈은 깊이를 모르므로 endpoint 수 비교와 버전·대상 일치만 확인한다. 전후 점검 설정을 같게 유지하는 것은 사용자 몫이다.
- 증거(응답 본문 조각)·공격 문자열은 보관하지 않는다(보고서가 외부로 나갈 때 민감 값이 따라가지 않게). 키는 지적 종류·대상 경로·메서드·파라미터 이름이다.
- ZAP 은 "이 경로는 인증이 있어야 한다"는 앱 지식을 모른다(접근 제어 A01 일부, 로그인 시도 제한 A07). 그 영역은 ARG 의 `web-probe` 가 맡는다.
"""
from __future__ import annotations

import json
import pathlib
import re
from datetime import date
from typing import Any
from urllib.parse import parse_qsl, urlsplit

SEVERITIES = ("HIGH", "MEDIUM", "LOW", "INFO")
RISK = {"HIGH": 3, "MEDIUM": 2, "LOW": 1, "INFO": 0}
CONFIDENCE = {"FALSE_POSITIVE": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3, "CONFIRMED": 4}
_NUM_SEG = re.compile(r"^(\d+|[0-9a-fA-F]{8}-[0-9a-fA-F-]{27,}|[0-9a-fA-F]{24,})$")
COVERAGE_GROWTH = 1.3        # head 가 base 보다 30% 넘게 더 많이 발견하면 범위가 달라진 것(주의만 표시)
COVERAGE_DROP = 0.7          # head 가 발견한 endpoint 수가 base 의 70% 미만이면 점검 범위 감소로 본다


class ZapError(ValueError):
    pass


def _sev(code: int) -> str:
    return {3: "HIGH", 2: "MEDIUM", 1: "LOW"}.get(code, "INFO")


def normalize_uri(uri: str) -> str:
    """스킴·호스트 소문자, 숫자·UUID 경로 조각은 {id}, 쿼리는 값을 버리고 이름만(정렬). 공격 문자열이 키에 섞이지 않게 한다."""
    try:
        p = urlsplit(uri or "")
    except ValueError:
        return str(uri)[:200]
    segs = ["{id}" if _NUM_SEG.match(s) else s for s in p.path.split("/")]
    q = ",".join(sorted({k for k, _ in parse_qsl(p.query, keep_blank_values=True)}))
    base = f"{p.scheme.lower()}://{p.netloc.lower()}{'/'.join(segs)}"
    return base + (f"?{q}" if q else "")


# ------------------------------------------------------------------ 보고서 읽기
def load_report(src: Any) -> dict:
    """ZAP traditional-json -> 정규화한 dict. src 는 경로 또는 이미 읽은 dict."""
    if isinstance(src, (str, pathlib.Path)):
        try:
            d = json.loads(pathlib.Path(src).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise ZapError(f"보고서를 읽을 수 없다: {src} ({e})") from None
    else:
        d = src
    if not isinstance(d, dict) or d.get("@programName") != "ZAP" or not isinstance(d.get("site"), list):
        raise ZapError("ZAP traditional-json 보고서가 아니다(@programName=ZAP, site[] 필요)")
    findings, sites, all_sites = [], [], []
    for s in d["site"]:
        site = str(s.get("@name") or "")
        all_sites.append(site)
        if s.get("alerts"):
            sites.append(site)       # 지적이 없는 site(예: ajax spider 가 시험 삼아 열어 본 https 쪽)는 '점검 대상'으로 세지 않는다
        for a in s.get("alerts") or []:
            try:
                risk, conf = int(a.get("riskcode", 0)), int(a.get("confidence", 0))
            except (TypeError, ValueError):
                raise ZapError(f"riskcode/confidence 가 숫자가 아니다: {a.get('name')}") from None
            cwe = a.get("cweid")
            cwe = int(cwe) if str(cwe).lstrip("-").isdigit() and int(cwe) > 0 else None
            ident = str(a.get("alertRef") or a.get("pluginid") or "")
            insts = a.get("instances") or [{}]
            for i in insts:
                findings.append({"id": ident, "plugin": str(a.get("pluginid") or ""), "name": str(a.get("name") or a.get("alert") or ident),
                                 "risk": risk, "severity": _sev(risk), "confidence": conf, "cwe": cwe, "site": site,
                                 "uri": normalize_uri(i.get("uri") or site), "method": str(i.get("method") or ""), "param": str(i.get("param") or "")})
    endpoints, keep_sites = None, set(sites or all_sites)
    for ins in d.get("insights") or []:        # site 마다 하나씩 있다. 점검 대상 site 것만 더한다(빈 https site 의 1 을 섞지 않는다)
        if ins.get("key") == "insight.endpoint.total" and (not ins.get("site") or ins.get("site") in keep_sites):
            try:
                endpoints = (endpoints or 0) + int(ins.get("statistic"))
            except (TypeError, ValueError):
                pass
    return {"scanner": {"name": "zap", "version": d.get("@version")}, "created_at": d.get("created") or d.get("@generated"), "sites": sorted(set(sites or all_sites)),
            "findings": findings, "coverage": {"endpoints": endpoints, "sites": len(set(sites or all_sites)), "uris": len({f["uri"] for f in findings})}}


def _key(f: dict) -> tuple:
    return (f["id"], f["site"], f["method"], f["uri"], f["param"])


def summarize(rep: dict, findings: list[dict] | None = None) -> dict:
    fs = rep["findings"] if findings is None else findings
    by = {s: sum(1 for f in fs if f["severity"] == s) for s in SEVERITIES}
    return {"total": len(fs), "by_severity": by, "alert_kinds": len({f["id"] for f in fs}), "endpoints": rep["coverage"]["endpoints"]}


# ------------------------------------------------------------------ 무시 목록
def load_ignore(path: str | pathlib.Path) -> list[dict]:
    """무시 목록 JSON: {"ignore":[{"id":"10096","reason":"...","expires":"2027-01-01"}]}. 사유는 필수(왜 무시하는지 남긴다)."""
    try:
        d = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ZapError(f"무시 목록을 읽을 수 없다: {path} ({e})") from None
    items = d.get("ignore") if isinstance(d, dict) else None
    if not isinstance(items, list):
        raise ZapError('무시 목록은 {"ignore":[{"id","reason","expires"?}]} 형식이어야 한다')
    for it in items:
        if not isinstance(it, dict) or not it.get("id") or not str(it.get("reason") or "").strip():
            raise ZapError(f"무시 항목에는 id 와 reason(사유)이 필요하다: {it}")
        if it.get("expires"):
            try:
                date.fromisoformat(str(it["expires"]))
            except ValueError:
                raise ZapError(f"expires 는 YYYY-MM-DD 여야 한다: {it}") from None
    return items


def _split_ignore(ignore: list[dict] | None, today: date) -> tuple[set[str], list[str]]:
    active, notes = set(), []
    for it in ignore or []:
        exp = it.get("expires")
        if exp and date.fromisoformat(str(exp)) < today:
            notes.append(f"무시 목록의 `{it['id']}` 는 {exp} 에 만료되어 더 이상 무시하지 않는다(사유: {it['reason']})")
            continue
        active.add(str(it["id"]))
    return active, notes


# ------------------------------------------------------------------ 비교·판정
def compare(base: dict, head: dict, fail_on: str = "HIGH", warn_on: str = "MEDIUM", min_confidence: str = "LOW", ignore: list[dict] | None = None,
            allow_drift: bool = False, today: date | None = None) -> dict:
    for name, val in (("fail_on", fail_on), ("warn_on", warn_on)):
        if val not in RISK:
            raise ZapError(f"{name} 은 {SEVERITIES} 중 하나")
    if min_confidence not in CONFIDENCE or min_confidence == "FALSE_POSITIVE":
        raise ZapError("min_confidence 는 LOW·MEDIUM·HIGH·CONFIRMED 중 하나")
    mc = CONFIDENCE[min_confidence]
    ignored_ids, notes = _split_ignore(ignore, today or date.today())
    blockers: list[str] = []

    def keep(f: dict) -> bool:
        return f["confidence"] >= mc and f["id"] not in ignored_ids and f["plugin"] not in ignored_ids

    bf, hf = [f for f in base["findings"] if keep(f)], [f for f in head["findings"] if keep(f)]
    bk, hk = {_key(f): f for f in bf}, {_key(f): f for f in hf}
    new = sorted((hk[k] for k in hk.keys() - bk.keys()), key=lambda f: (-f["risk"], f["id"], f["uri"]))
    resolved = sorted((bk[k] for k in bk.keys() - hk.keys()), key=lambda f: (-f["risk"], f["id"], f["uri"]))
    existing = [hk[k] for k in hk.keys() & bk.keys()]
    cnt = lambda xs: {s: sum(1 for f in xs if f["severity"] == s) for s in SEVERITIES}

    # 비교 가능성: 같은 도구·같은 대상·비슷한 점검 범위여야 "새 지적 없음"이 의미가 있다
    bv, hv = base["scanner"].get("version"), head["scanner"].get("version")
    if bv != hv:
        notes.append(f"ZAP 버전이 다르다({bv} vs {hv}) — 규칙 집합이 달라져 건수가 달라질 수 있다")
        blockers.append("ZAP 버전 불일치")
    if base["sites"] != head["sites"]:
        notes.append(f"점검 대상이 다르다({base['sites']} vs {head['sites']})")
        blockers.append("점검 대상 불일치")
    be, he = base["coverage"]["endpoints"], head["coverage"]["endpoints"]
    if be is None or he is None:
        notes.append("점검 범위(발견한 endpoint 수)를 보고서에서 알 수 없다 — ZAP 2.15 이상의 traditional-json `insights` 가 필요하다")
    elif be and he < COVERAGE_DROP * be:
        notes.append(f"head 의 점검 범위가 줄었다(endpoint {he} < base {be} 의 {int(COVERAGE_DROP * 100)}%) — 새 지적이 없어도 덜 본 것일 수 있다")
        blockers.append("head 점검 범위 감소")
    elif be and he > COVERAGE_GROWTH * be:
        notes.append(f"head 의 점검 범위가 크게 늘었다(endpoint {he} > base {be} 의 {int(COVERAGE_GROWTH * 100)}%) — 새 지적 중 일부는 코드 변경이 아니라 더 많이 본 결과일 수 있다. base 와 head 를 같은 설정으로 다시 점검하길 권한다")
    if head["coverage"]["sites"] == 0:
        notes.append("head 보고서에 점검 대상 site 가 없다 — 아무것도 보지 못했다")
        blockers.append("점검 결과 없음")
    if allow_drift:
        blockers = []
        notes.append("--allow-drift: 위 불일치를 차단 사유로 보지 않고 주의로만 표시했다")

    n_ge = lambda sev: sum(1 for f in new if f["risk"] >= RISK[sev])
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
    return {"schema_version": "0.1-draft", "decision": decision, "reasons": reasons,
            "policy": {"fail_on": fail_on, "warn_on": warn_on, "min_confidence": min_confidence, "ignored_ids": sorted(ignored_ids)},
            "base": {"summary": summarize(base, bf), "scanner": base["scanner"]}, "head": {"summary": summarize(head, hf), "scanner": head["scanner"]},
            "delta": {"new": new, "resolved": resolved, "existing_count": len(existing), "existing_by_severity": cnt(existing),
                      "new_by_severity": cnt(new), "resolved_by_severity": cnt(resolved)},
            "comparability": {"ok": not blockers, "notes": notes}}


def markdown(res: dict, max_rows: int = 8) -> str:
    d, b, h = res["delta"], res["base"]["summary"], res["head"]["summary"]
    tag = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "not_ready": "NOT READY"}[res["decision"]]
    p = res["policy"]
    L = ["**Agent Reliability Gate · 웹 점검(ZAP) 변화**", "",
         f"**판정 {tag}** · 정책: {p['fail_on']} 이상 새 지적이면 FAIL, {p['warn_on']} 이상이면 WARN · 신뢰도 {p['min_confidence']} 이상만 센다", "",
         "| 위험도 | base | head | 새로 생김 | 없어짐 | 기존(변화 없음) |", "|---|---|---|---|---|---|"]
    for s in SEVERITIES:
        row = (b["by_severity"][s], h["by_severity"][s], d["new_by_severity"][s], d["resolved_by_severity"][s], d["existing_by_severity"][s])
        if any(row):
            L.append(f"| {s} | " + " | ".join(str(x) for x in row) + " |")
    L.append(f"| 합계 | {b['total']} | {h['total']} | {len(d['new'])} | {len(d['resolved'])} | {d['existing_count']} |")
    if b["endpoints"] is not None or h["endpoints"] is not None:
        L += ["", f"점검 범위(발견한 endpoint): base {b['endpoints']} · head {h['endpoints']}"]
    if d["new"]:
        L += ["", "**새로 생긴 지적**"] + [f"- [{f['severity']}] {f['name']} — `{f['method']} {f['uri']}`" + (f" (param `{f['param']}`)" if f["param"] else "") for f in d["new"][:max_rows]]
        if len(d["new"]) > max_rows:
            L.append(f"- … 외 {len(d['new']) - max_rows}건")
    if res["reasons"]:
        L += ["", "**사유**"] + [f"- {r}" for r in res["reasons"]]
    if res["comparability"]["notes"]:
        L += ["", "**주의(스캐너가 보지 못했거나 비교가 어려운 것)**"] + [f"- {n}" for n in res["comparability"]["notes"]]
    L += ["", "_ZAP 이 찾은 것만 봅니다. **새 지적이 없다는 것이 안전을 뜻하지 않습니다.** 앱 고유의 접근 제어·업무 논리는 보지 못합니다._"]
    return "\n".join(L)
