"""Calibrate evidence_combined weights (#248): w_rule * rule_score + (1 - w_rule) * judge_score against a reference label.

Input: JSONL rows {"id", "rule": float|null, "judge": float|null, "y": 0|1} (no log text). y = 1 when the evidence is good
(for LogSage: the model's quote falls inside the human-marked failure region). Reports, per w_rule on a grid, the ROC AUC and
the best balanced accuracy over thresholds. No model calls.
The rows themselves (y from the LogSage human region) were built from unlicensed raw logs kept outside git; that step is not committed.
"""
from __future__ import annotations

import argparse
import json
import pathlib


def auc(scores: list[float], ys: list[int]) -> float | None:
    """Probability that a random positive scores above a random negative (ties count half)."""
    pos = [s for s, y in zip(scores, ys) if y]
    neg = [s for s, y in zip(scores, ys) if not y]
    if not pos or not neg:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def balanced_accuracy(scores, ys, thr) -> float:
    tp = sum(s >= thr and y for s, y in zip(scores, ys)); fn = sum(s < thr and y for s, y in zip(scores, ys))
    tn = sum(s < thr and not y for s, y in zip(scores, ys)); fp = sum(s >= thr and not y for s, y in zip(scores, ys))
    tpr = tp / (tp + fn) if tp + fn else 0.0
    tnr = tn / (tn + fp) if tn + fp else 0.0
    return (tpr + tnr) / 2


def combined(rule, judge, w_rule):
    """Same combination the product uses (arg.evidence.combine), so the sweep measures what runs ship."""
    from arg import evidence as ev
    return ev.combine(rule, judge, {"w_rule": w_rule, "w_judge": 1 - w_rule})


def sweep(rows: list[dict], grid=None) -> list[dict]:
    grid = grid or [i / 10 for i in range(11)]
    out = []
    for w in grid:
        pairs = [(combined(r["rule"], r["judge"], w), r["y"]) for r in rows]
        pairs = [(s, y) for s, y in pairs if s is not None]
        sc, ys = [p[0] for p in pairs], [p[1] for p in pairs]
        thrs = sorted(set(sc))
        best = max(((balanced_accuracy(sc, ys, t), t) for t in thrs), default=(None, None))
        out.append({"w_rule": w, "n": len(sc), "auc": auc(sc, ys), "best_bal_acc": best[0], "best_threshold": best[1],
                    "bal_acc_at_0.20": balanced_accuracy(sc, ys, 0.20) if sc else None})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("rows")
    a = ap.parse_args(argv)
    rows = [json.loads(l) for l in pathlib.Path(a.rows).read_text(encoding="utf-8").splitlines() if l.strip()]
    print(json.dumps({"n": len(rows), "positives": sum(r["y"] for r in rows), "sweep": sweep(rows)}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
