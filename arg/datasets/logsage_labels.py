"""LogSage 94건 원인 라벨링 보조(#174): 라벨러 출력 파싱, 일치도(Cohen kappa), 라벨 파일 검증, 근거 위치 채점.

모델 호출은 하지 않는다(호출은 scripts/logsage_labels.py). 여기 함수는 모두 순수 함수라 모델 없이 시험한다.
커밋 대상 라벨 파일에는 **로그 원문 줄을 넣지 않는다**(LogSage 는 라이선스 표기 없음): 케이스 id, 라벨, 라벨러 표, 조정 메모뿐이다.
"""
from __future__ import annotations

import json
import re
from collections import Counter

from . import labels as _labels
from .. import evidence as _ev

LABELS = _labels.LABELS
STATUS = "provisional"          # 사람 확정 전 임시 정답(라벨러가 모델이므로)
MAX_NOTE = 240


def parse_votes(text: str, ids: list[str]) -> dict[str, dict]:
    """라벨러 출력(줄마다 JSON 객체 {"id","label","reason"})에서 id별 투표를 뽑는다. 못 읽거나 라벨이 체계 밖이면 빠진다."""
    out: dict[str, dict] = {}
    want = set(ids)
    for m in re.finditer(r"\{[^{}]*\}", text or ""):
        try:
            o = json.loads(m.group(0))
        except ValueError:
            continue
        cid, lab = o.get("id"), o.get("label")
        if cid in want and lab in LABELS and cid not in out:
            out[cid] = {"label": lab, "reason": str(o.get("reason", ""))[:300]}
    return out


def agreement(a: dict[str, str], b: dict[str, str]) -> dict:
    """두 라벨러의 공통 id 에 대해 raw 일치율과 Cohen kappa. 기대 일치가 1 이면 kappa 는 None."""
    ids = sorted(set(a) & set(b))
    n = len(ids)
    if n == 0:
        return {"n": 0, "raw": None, "kappa": None, "disagree": []}
    agree = sum(a[i] == b[i] for i in ids)
    ca, cb = Counter(a[i] for i in ids), Counter(b[i] for i in ids)
    po = agree / n
    pe = sum(ca[k] * cb.get(k, 0) for k in ca) / (n * n)
    kappa = None if pe >= 1 else (po - pe) / (1 - pe)
    return {"n": n, "raw": po, "kappa": kappa, "disagree": [i for i in ids if a[i] != b[i]]}


def build_rows(ids: list[str], votes: dict[str, dict[str, str]], final: dict[str, tuple[str, str]]) -> list[dict]:
    """votes: 라벨러 이름 -> {id: label}. final: id -> (라벨, 조정 메모). 일치하면 메모는 비어도 된다."""
    rows = []
    for i in ids:
        v = {k: d[i] for k, d in votes.items() if i in d}
        lab, note = final[i]
        rows.append({"id": i, "label": lab, "status": STATUS, "labelers": v,
                     "agreed": len(set(v.values())) == 1 and len(v) == len(votes), "note": note})
    return rows


def validate_rows(rows: list[dict], banned_fragments: list[str] | None = None) -> list[str]:
    """라벨 파일 검증. 문제 목록을 돌려준다(빈 목록이면 통과). banned_fragments 는 로그 원문 줄이 새지 않았는지 보는 용도다."""
    errs, seen = [], set()
    for r in rows:
        i = r.get("id", "?")
        if i in seen:
            errs.append(f"{i}: id 중복")
        seen.add(i)
        if r.get("label") not in LABELS:
            errs.append(f"{i}: 라벨이 체계 밖")
        if r.get("status") != STATUS:
            errs.append(f"{i}: status 가 {STATUS} 아님")
        for k, lab in (r.get("labelers") or {}).items():
            if lab not in LABELS:
                errs.append(f"{i}: 라벨러 {k} 의 라벨이 체계 밖")
        note = r.get("note", "")
        if len(note) > MAX_NOTE or "\n" in note:
            errs.append(f"{i}: 메모가 길거나 여러 줄(원문 유입 의심)")
        if not r.get("agreed") and not note:
            errs.append(f"{i}: 불일치인데 조정 메모 없음")
        for frag in banned_fragments or []:
            if frag and frag in json.dumps(r, ensure_ascii=False):
                errs.append(f"{i}: 로그 원문 조각 포함")
    return errs


def _line_hits(quote: str, log_lines: list[str]) -> list[int]:
    """정규화한 인용이 들어 있는 줄 번호(1-기준) 목록."""
    return [n for n, ln in enumerate(log_lines, 1) if quote and quote in _ev._norm(ln)]


def _as_label_evidence(output: str) -> str:
    """classify-p1 answers with a JSON object {"label", "evidence"}; evidence.quotes reads "label\nEvidence: ..." text."""
    import re as _re
    m = _re.search(r"\{.*\}", output or "", _re.S)
    if m:
        try:
            j = json.loads(m.group(0))
        except ValueError:
            return output
        if isinstance(j, dict) and isinstance(j.get("evidence"), str) and j["evidence"].strip():
            return f"{j.get('label', '')}\nEvidence: {j['evidence']}"
    return output


def locate(output: str, log: str, region: tuple[int, int]) -> dict:
    """모델 출력의 근거 인용이 사람이 표시한 구간(region, 1-기준 포함)에 있는지.
    quotes: 인용 수, located: 로그에서 찾은 수, in_region: 구간 안에 한 줄이라도 걸친 수.
    hit_any: 구간 안 인용이 하나라도 있음, all_in: 찾은 인용이 모두 구간 안, measurable: 인용이 하나라도 있음."""
    qs = _ev.quotes(_as_label_evidence(output))
    lines = log.splitlines()
    s, e = region
    located = in_region = 0
    for q in qs:
        hits = _line_hits(q, lines)
        if hits:
            located += 1
            in_region += any(s <= h <= e for h in hits)
    return {"quotes": len(qs), "located": located, "in_region": in_region, "measurable": bool(qs),
            "hit_any": in_region > 0, "all_in": located > 0 and in_region == located}
