"""Measure pr-check LLM items on the labelled diff corpus (#176): per-item precision, recall, flip rate over repeats.

Uses the same judge as `arg pr-check --llm` (arg.checklist.make_judge, real model calls). Prints a summary JSON and writes
per-call verdicts to --out (no diff text in the output).
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures as cf
import json
import pathlib

from arg import checklist as ck, diffparse

CORPUS = pathlib.Path(__file__).resolve().parents[1] / "data" / "checklist" / "llm_item_corpus.jsonl"


def summarize(calls: list[dict]) -> dict:
    """Per item: majority verdict precision/recall, unparsed count, cases whose verdict changed across repeats."""
    out = {}
    by_item = collections.defaultdict(list)
    for c in calls:
        by_item[c["item"]].append(c)
    for item, cs in sorted(by_item.items()):
        per_case = collections.defaultdict(list)
        for c in cs:
            per_case[(c["id"], c["label"])].append(c["verdict"])
        tp = fp = fn = tn = 0
        flips = unparsed = undecided = 0
        for (_, label), vs in per_case.items():
            parsed = [v for v in vs if v in ("yes", "no")]
            unparsed += len(vs) - len(parsed)
            flips += len(set(parsed)) > 1
            yes = sum(v == "yes" for v in parsed)
            if not parsed or yes * 2 == len(parsed):      # no usable verdict or a tie: not counted as either answer
                undecided += 1
                continue
            maj = "yes" if yes * 2 > len(parsed) else "no"
            if label == "yes":
                tp, fn = tp + (maj == "yes"), fn + (maj != "yes")
            else:
                fp, tn = fp + (maj == "yes"), tn + (maj != "yes")
        out[item] = {"cases": len(per_case), "positives": tp + fn, "negatives": fp + tn, "tp": tp, "fp": fp, "fn": fn, "tn": tn,
                     "precision": tp / (tp + fp) if tp + fp else None, "recall": tp / (tp + fn) if tp + fn else None,
                     "flip_cases": flips, "unparsed_calls": unparsed, "undecided_cases": undecided}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--model", required=True)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    items = {i["id"]: i for i in ck.load()["items"]}
    rows = [json.loads(l) for l in CORPUS.read_text(encoding="utf-8").splitlines() if l.strip()]
    judge = ck.make_judge(a.model)

    def one(job):
        row, rep = job
        verdict, reason, _ = judge(items[row["item"]], diffparse.parse(row["diff"]))
        return {"id": row["id"], "item": row["item"], "label": row["label"], "rep": rep, "verdict": verdict, "reason": reason[:200]}
    with cf.ThreadPoolExecutor(4) as ex:
        calls = list(ex.map(one, [(r, k) for k in range(1, a.repeats + 1) for r in rows]))
    summ = {"model": a.model, "repeats": a.repeats, "usage": judge.usage, "items": summarize(calls)}
    pathlib.Path(a.out).write_text(json.dumps({**summ, "calls": calls}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summ, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
