"""기록한 호출을 읽는 도구(경로 3, 계획 8-4 의 D-30 축소 범위): 요약, 표본을 케이스 파일로, 프롬프트·모델 변경 감지. 모델 호출은 없다.

기간 비교 품질 평가·알림은 만들지 않았다(D-30: 알림 제외). 변경은 보고서 항목으로만 보여 준다.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict


def summarize(records: list[dict]) -> dict:
    n = len(records)
    err = sum(1 for r in records if r.get("status") == "error")
    lat = sorted(r["latency_ms"] for r in records if r.get("latency_ms") is not None)
    toks = sum((r.get("prompt_tokens") or 0) + (r.get("completion_tokens") or 0) for r in records)
    cost_known = [r["cost"] for r in records if r.get("cost") is not None]
    return {"calls": n, "errors": err, "error_rate": (err / n) if n else None,
            "latency_p50_ms": lat[len(lat) // 2] if lat else None, "latency_p90_ms": lat[min(len(lat) - 1, int(len(lat) * 0.9))] if lat else None,
            "tokens": toks, "cost": sum(cost_known) if cost_known else None, "cost_known_calls": len(cost_known),
            "by_prompt": dict(Counter((r.get("prompt") or {}).get("name") or "(이름 없음)" for r in records)),
            "by_model": dict(Counter(r.get("model_requested") or "(미기록)" for r in records))}


def changes(records: list[dict]) -> dict:
    """같은 프롬프트 이름에서 지문이 바뀐 시점, 같은 요청 모델에서 응답 식별자가 바뀐 시점을 시간순으로 찾는다.
    PR 을 거치지 않고 바뀐 것을 알림 없이 보고서에 보이기 위한 것이다(D-30)."""
    prompt_seen: dict[str, str] = {}
    model_seen: dict[str, str] = {}
    out = {"prompt_changes": [], "model_changes": []}
    for r in sorted(records, key=lambda x: x.get("ts", "")):
        p = r.get("prompt") or {}
        if p.get("name") and p.get("digest"):
            old = prompt_seen.get(p["name"])
            if old is not None and old != p["digest"]:
                out["prompt_changes"].append({"at": r.get("ts"), "prompt": p["name"], "from": old, "to": p["digest"], "version": p.get("version")})
            prompt_seen[p["name"]] = p["digest"]
        m, resp = r.get("model_requested"), r.get("model_response")
        if m and resp:
            old = model_seen.get(m)
            if old is not None and old != resp:
                out["model_changes"].append({"at": r.get("ts"), "model": m, "from": old, "to": resp})
            model_seen[m] = resp
    return out


def sample_cases(records: list[dict], n: int, seed: int = 0, prompt: str | None = None, require_io: bool = True) -> list[dict]:
    """기록에서 표본 n 건을 골라 케이스(`id`, `evidence`, 출처 메타)로 바꾼다(라벨 없음). 결정적: 지문과 seed 의 해시 순서.
    입력 본문이 없는 기록(저장 끔)은 케이스로 만들 수 없어 제외한다. 같은 입력은 한 번만 넣는다."""
    seen: set[str] = set()
    pool = []
    for r in records:
        if r.get("status") != "ok" or (prompt and (r.get("prompt") or {}).get("name") != prompt):
            continue
        if require_io and not r.get("input"):
            continue
        d = r.get("input_digest") or hashlib.sha256((r.get("input") or "").encode()).hexdigest()[:16]
        if d in seen:
            continue
        seen.add(d)
        pool.append((hashlib.sha256(f"{seed}|{d}".encode()).hexdigest(), d, r))
    pool.sort(key=lambda x: x[0])
    return [{"id": f"call-{d}", "category": None, "expected_root_cause": None, "evidence": r["input"],
             "source": {"prompt": (r.get("prompt") or {}).get("name"), "ts": r.get("ts")}} for _, d, r in pool[:n]]


def write_cases(cases: list[dict], path) -> None:
    import pathlib
    pathlib.Path(path).write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases), encoding="utf-8")
