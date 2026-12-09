"""시나리오 재현(피드백 1: 다른 팀·다른 과제에서 재현): 저장된 에이전트 출력으로 base·head 결과 문서를 만들고,
팀 정책마다 평가 템플릿 적용 -> 비교 -> 결정을 모델 호출 없이 낸다.

시나리오 폴더(scenarios/<id>/)
- scenario.yaml : id, title, source(kind, url, checked_at, summary — 자기 말로 쓴 요약), change, task, repeats, models,
                  expected(정책 이름 -> {decision, requires_approval?, improvement?}) — **실행 전에** 적는다. 결과를 본 뒤 고치지 않는다
- cases.jsonl   : 한 줄에 케이스 하나. {case_id, input, expected_label, base: 기록, head: 기록}
                  기록 = {output, prediction, tool_calls?, prompt_tokens, completion_tokens, cost_usd, latency_ms}
                  또는 반복별 기록의 목록(길이 = repeats). 한 개면 모든 반복에 같은 기록을 쓴다
데이터는 모두 합성이다. 실제 고객·로그의 개인정보를 넣지 않는다.

승인 가정: 시나리오 데이터셋은 정책 파일의 승인 데이터셋이 아니다. 규칙 판정을 보려는 재현이라 `assume_approved=True`(기본)면
해석된 정책에 이 시나리오의 데이터셋 지문과 threshold 승인을 넣고, 결과에 `approval_assumed: true` 를 남긴다. 실제 게이트(arg gate)는 이렇게 하지 않는다.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import pathlib

import yaml

from . import checks as chk_mod
from . import compare as cp
from . import policy as pol
from . import policy_resolve as pr

DECISIONS = ("pass", "warn", "fail", "not_ready")


class ScenarioError(ValueError):
    pass


def load(scn_dir) -> tuple[dict, list[dict]]:
    d = pathlib.Path(scn_dir)
    try:
        meta = yaml.safe_load((d / "scenario.yaml").read_text(encoding="utf-8"))
        lines = (d / "cases.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError as e:
        raise ScenarioError(f"{d.name}: 시나리오 파일을 읽지 못했다: {e}") from None
    if not isinstance(meta, dict):
        raise ScenarioError(f"{d.name}: scenario.yaml 은 매핑이어야 한다")
    for k in ("id", "title", "source", "change", "expected"):
        if not meta.get(k):
            raise ScenarioError(f"{d.name}: scenario.yaml 에 {k} 가 없다")
    src = meta["source"]
    if not isinstance(src, dict) or src.get("kind") not in ("security_news", "dev_news", "ci_data", "hypothetical") \
            or not src.get("summary") or (src.get("kind") != "hypothetical" and not (src.get("url") and src.get("checked_at"))):
        raise ScenarioError(f"{d.name}: source 는 kind(security_news|dev_news|ci_data|hypothetical), summary, 그리고 가상이 아니면 url·checked_at 이 필요하다")
    for name, exp in meta["expected"].items():
        if not isinstance(exp, dict) or exp.get("decision") not in DECISIONS:
            raise ScenarioError(f"{d.name}: expected.{name}.decision 은 {DECISIONS} 중 하나여야 한다")
    cases = [json.loads(ln) for ln in lines if ln.strip()]
    if not cases:
        raise ScenarioError(f"{d.name}: cases.jsonl 이 비어 있다")
    return meta, cases


def _records(c: dict, side: str, repeats: int) -> list[dict]:
    r = c.get(side)
    if isinstance(r, dict):
        return [r] * repeats
    if isinstance(r, list) and len(r) == repeats and all(isinstance(x, dict) for x in r):
        return r
    raise ScenarioError(f"케이스 {c.get('case_id')}: {side} 는 기록 하나 또는 반복 수({repeats})만큼의 목록이어야 한다")


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _std(xs):
    xs = [x for x in xs if x is not None]
    if len(xs) < 2:
        return 0.0 if xs else None
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def dataset_digest(meta: dict, cases: list[dict]) -> str:
    body = [{"id": c["case_id"], "input": c.get("input"), "label": c.get("expected_label")} for c in cases]
    return hashlib.sha256(json.dumps({"scenario": meta["id"], "cases": body}, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def build_doc(meta: dict, cases: list[dict], side: str) -> dict:
    """저장된 기록으로 공통 결과 문서(arg/schema/arg-result.schema.json)를 만든다."""
    repeats = int(meta.get("repeats", 3))
    models = meta.get("models") or {}
    out_cases, per_rep = [], {}
    for c in cases:
        for i, rec in enumerate(_records(c, side, repeats), start=1):
            correct = None if c.get("expected_label") is None else float(rec.get("prediction") == c["expected_label"])
            pt, ct = rec.get("prompt_tokens"), rec.get("completion_tokens")
            case = {"case_id": c["case_id"], "repeat_index": i, "status": "passed" if correct else "failed", "error": None, "trace_ref": None,
                    "prediction": rec.get("prediction"), "output": rec.get("output"),
                    "metrics": [{"name": "correctness", "domain": "quality", "value": correct, "unit": "ratio", "direction": "higher_is_better",
                                 "source": "rule", "availability": "measured" if correct is not None else "missing"}],
                    "usage": {"tokens": {"prompt": pt, "completion": ct}, "cost_amount": rec.get("cost_usd"),
                              "cost_status": "measured" if rec.get("cost_usd") is not None else "unknown_price",
                              "cost_source": "configured_price" if rec.get("cost_usd") is not None else "none",
                              "currency": "USD", "latency_ms": rec.get("latency_ms")}}
            if "tool_calls" in rec:
                case["tool_calls"] = copy.deepcopy(rec["tool_calls"])
            out_cases.append(case)
            r = per_rep.setdefault(i, {"correct": [], "tokens": [], "cost": [], "lat": []})
            r["correct"].append(correct)
            r["tokens"].append(None if pt is None or ct is None else pt + ct)
            r["cost"].append(rec.get("cost_usd"))
            r["lat"].append(rec.get("latency_ms"))
    reps = [per_rep[k] for k in sorted(per_rep)]

    def met(name, key, unit, direction, source):
        vals = [_mean(r[key]) if all(v is not None for v in r[key]) else None for r in reps]
        known = [v for v in vals if v is not None]
        return {"name": name, "mean": _mean(known) if len(known) == len(vals) else None, "stddev": _std(known) if len(known) == len(vals) else None,
                "n": len(out_cases), "unit": unit, "direction": direction, "source": source}
    metrics = [met("correctness", "correct", "ratio", "higher_is_better", "rule"),
               met("tokens", "tokens", "count", "lower_is_better", "gateway"),
               met("cost", "cost", "usd", "lower_is_better", "gateway"),
               met("latency", "lat", "ms", "lower_is_better", "runner")]
    n_case = len(cases)
    return {"schema_version": "0.1-draft",
            "run": {"run_id": f"{meta['id']}-{side}", "ref": side, "created_at": meta.get("recorded_at", "2026-12-09T00:00:00Z"),
                    "dataset": {"id": f"scenario-{meta['id']}", "version": "1", "digest": dataset_digest(meta, cases), "n_cases": n_case},
                    "agent": {"model": models.get(side, "recorded"), "prompt_id": f"{meta.get('task', 'task')}-{side}"},
                    "evaluator": {"runner": "scenario-recorded"}, "repeats": repeats},
            "cases": out_cases,
            "summary": {"metrics": metrics, "usage": {}}}


def _assume_approved(flat: dict, digest: str) -> dict:
    flat = copy.deepcopy(flat)
    flat["approval"] = {"dataset_digest": digest, "dataset_approved_by": "scenario(가정)", "thresholds_approved": True,
                        "evidence_ref": "arg/scenario.py: 시나리오 재현은 승인을 가정한다(실제 승인 아님)"}
    return flat


def run(scn_dir, policy_paths, checks_dir=None, assume_approved: bool = True) -> dict:
    """시나리오 하나를 정책 여러 개로 판정한다. 반환: {scenario, results: {정책 이름: {decision, ..., expected, match}}}."""
    meta, cases = load(scn_dir)
    base, head = build_doc(meta, cases, "base"), build_doc(meta, cases, "head")
    digest = base["run"]["dataset"]["digest"]
    results = {}
    for p in policy_paths:
        flat, checks = pr.resolve(p, checks_dir)
        if assume_approved:
            flat = _assume_approved(flat, digest)
        policy = pol.load(flat)
        b, h = chk_mod.apply(base, checks), chk_mod.apply(head, checks)
        res = cp.compare(b, h)
        out = pol.decide(res, policy)
        name = flat["name"]
        exp = (meta.get("expected") or {}).get(name)
        got = {"decision": out["decision"], "requires_approval": out["requires_approval"], "exit_code": out["exit_code"],
               "improvement": (out.get("improvement") or {}).get("applied"), "mode": out["mode"],
               "reasons": [{"rule": r["rule"], "severity": r["severity"], "kind": r.get("kind")} for r in out["reasons"]],
               "policy_digest": out["policy"].get("digest"), "approval_assumed": assume_approved}
        if exp:
            got["expected"] = exp
            got["match"] = all(got.get(k) == v for k, v in exp.items() if k in ("decision", "requires_approval", "improvement"))
        results[name] = got
    return {"scenario": meta["id"], "title": meta["title"], "source": meta["source"], "results": results}


def run_all(roots, policy_paths, checks_dir=None) -> list[dict]:
    """roots: scenarios 폴더(아래 */scenario.yaml) 또는 시나리오 폴더 하나, 또는 그 목록."""
    dirs = []
    for root in ([roots] if isinstance(roots, (str, pathlib.Path)) else roots):
        root = pathlib.Path(root)
        dirs += [root] if (root / "scenario.yaml").exists() else sorted(p.parent for p in root.glob("*/scenario.yaml"))
    if not dirs:
        raise ScenarioError(f"scenario.yaml 이 있는 폴더가 없다: {roots}")
    return [run(d, policy_paths, checks_dir) for d in dirs]


def markdown(rows: list[dict]) -> str:
    pols = sorted({n for r in rows for n in r["results"]})
    L = ["| 시나리오 | 출처 | " + " | ".join(pols) + " |", "|---|---|" + "---|" * len(pols)]
    for r in rows:
        cells = []
        for n in pols:
            g = r["results"].get(n)
            if not g:
                cells.append("—")
                continue
            d = g["decision"].upper() + (" (승인 대기)" if g["requires_approval"] else "") + (" · 개선" if g["improvement"] else "")
            if "match" in g:
                d += " ✓" if g["match"] else f" ✗ 기대 {g['expected']['decision'].upper()}"
            cells.append(d)
        L.append(f"| `{r['scenario']}` {r['title']} | {r['source']['kind']} | " + " | ".join(cells) + " |")
    n = sum(1 for r in rows for g in r["results"].values() if "match" in g)
    ok = sum(1 for r in rows for g in r["results"].values() if g.get("match"))
    L += ["", f"사전 기대 판정과 일치: {ok}/{n}. 시나리오 재현은 승인을 가정한다(approval_assumed). 저장된 출력이라 모델 호출이 없다."]
    return "\n".join(L)
