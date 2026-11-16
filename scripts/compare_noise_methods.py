"""Run both noise methods (within_noise vs paired_noninferiority) on A/A and planted-regression pairs (#189).

Usage: python scripts/compare_noise_methods.py RUNS_DIR [--regression-head PATH] [--delta 3.0]
RUNS_DIR holds subdirectories with base.json/head.json result files (arg-pr-eval artifacts). Runs sharing the same
dataset digest, prompt digest and model are treated as the same system, so any two of them form an A/A pair.
No model calls. Output: a Markdown table with false-alarm and detection rates per method.
"""
import argparse
import copy
import itertools
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from arg import compare as cp, policy as pol  # noqa: E402


def policy_for(method: str, delta: float):
    return pol.load({"version": 1, "name": method, "noise_method": method, "approval": {"thresholds_approved": True},
                     "rules": [{"metric": "correctness", "max_drop_pp": delta}]})


def alarms(base, head, policies) -> dict:
    """Per method: does the correctness rule raise a fail-severity violation for this pair?"""
    res = cp.compare(base, head)
    return {m: any(r["rule"] == "metric.correctness" and r["severity"] == "fail" for r in pol.decide(res, p)["reasons"])
            for m, p in policies.items()}


def load_runs(root: pathlib.Path):
    docs = []
    for f in sorted(root.glob("*/*.json")):
        if f.name in ("base.json", "head.json"):
            docs.append((f.parent.name, f.stem, json.loads(f.read_text(encoding="utf-8"))))
    return docs


def system_key(d):
    r = d["run"]
    return (r["dataset"]["digest"], r["agent"].get("prompt_digest"), r["agent"]["model"], r["repeats"])


def plant_drop(doc, case_ids):
    """Copy of a run in which the given cases are all wrong (a synthetic regression)."""
    out = copy.deepcopy(doc)
    for c in out["cases"]:
        if c["case_id"] in case_ids:
            for m in c["metrics"]:
                if m["name"] == "correctness":
                    m["value"] = 0.0
    vals = [m["value"] for c in out["cases"] for m in c["metrics"] if m["name"] == "correctness" and m["value"] is not None]
    for m in out["summary"]["metrics"]:
        if m["name"] == "correctness":
            m["mean"] = sum(vals) / len(vals)
    return out


def rate(flags):
    return f"{sum(flags)}/{len(flags)} ({100.0 * sum(flags) / len(flags):.0f}%)" if flags else "-"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("runs_dir")
    ap.add_argument("--regression-head", help="head.json of the intentional regression PR")
    ap.add_argument("--delta", type=float, default=3.0)
    a = ap.parse_args(argv)
    policies = {m: policy_for(m, a.delta) for m in ("within_noise", "paired_noninferiority")}
    docs = load_runs(pathlib.Path(a.runs_dir))
    key = system_key(next(d for _, n, d in docs if n == "base"))
    same = [(rid, n, d) for rid, n, d in docs if system_key(d) == key]
    natural = [(d1, d2) for rid in sorted({r for r, _, _ in same}) for d1 in [x for r, n, x in same if r == rid and n == "base"]
               for d2 in [x for r, n, x in same if r == rid and n == "head"]]
    allpairs = [(x[2], y[2]) for x, y in itertools.combinations(same, 2)]
    rows = [("A/A natural (base vs head, same CI run)", natural), ("A/A all pairs of the same system", allpairs)]
    cases = sorted({c["case_id"] for c in same[0][2]["cases"]})
    for k in (1, 2):
        # the first k cases (sorted by id) lose every repeat
        rows.append((f"Planted: {k} case(s) all wrong (-{100.0 * k / len(cases):.1f}%p)",
                     [(b, plant_drop(h, set(cases[:k]))) for b, h in natural]))
    if a.regression_head:
        rh = json.loads(pathlib.Path(a.regression_head).read_text(encoding="utf-8"))
        rows.append(("Real regression (#277 head vs every same-system base)", [(d, rh) for _, n, d in same if n == "base"]))
    print(f"delta = {a.delta:g}%p, systems runs = {len(same)}\n")
    print("| 데이터 | 쌍 수 | within_noise 경보 | paired_noninferiority 경보 |\n|---|---|---|---|")
    for label, pairs in rows:
        res = [alarms(b, h, policies) for b, h in pairs]
        print(f"| {label} | {len(pairs)} | {rate([r['within_noise'] for r in res])} | {rate([r['paired_noninferiority'] for r in res])} |")


if __name__ == "__main__":
    main()
