"""#176: the labelled corpus for pr-check LLM items is valid and the measurement summary counts correctly (no model calls)."""
import importlib.util
import json
import pathlib

from arg import checklist as ck, diffparse

ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("measure_llm_items", ROOT / "scripts" / "measure_llm_items.py")
m = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m)
CORPUS = ROOT / "data" / "checklist" / "llm_item_corpus.jsonl"


def test_corpus_covers_every_llm_item_with_balanced_labels_and_parsable_diffs():
    rows = [json.loads(l) for l in CORPUS.read_text(encoding="utf-8").splitlines() if l.strip()]
    llm_items = {i["id"] for i in ck.load()["items"] if i.get("method") == "llm"}
    assert {r["item"] for r in rows} == llm_items
    for item in llm_items:
        labels = [r["label"] for r in rows if r["item"] == item]
        assert labels.count("yes") >= 6 and labels.count("no") >= 6
    assert len({r["id"] for r in rows}) == len(rows)
    assert all(diffparse.parse(r["diff"]) for r in rows)
    assert all(ck.diff_excerpt(diffparse.parse(r["diff"]), 12000)[0] for r in rows)


def test_summary_uses_majority_and_counts_flips():
    calls = [{"id": "a", "item": "x", "label": "yes", "verdict": v} for v in ("yes", "no", "yes")] + \
            [{"id": "b", "item": "x", "label": "no", "verdict": v} for v in ("yes", "yes", "no")] + \
            [{"id": "c", "item": "x", "label": "no", "verdict": v} for v in ("no", None, "no")]
    s = m.summarize(calls)["x"]
    assert (s["tp"], s["fp"], s["fn"], s["tn"]) == (1, 1, 0, 1)
    assert s["precision"] == 0.5 and s["recall"] == 1.0 and s["flip_cases"] == 2 and s["unparsed_calls"] == 1


def test_cases_without_a_majority_are_not_counted_as_no():
    calls = [{"id": "t", "item": "x", "label": "yes", "verdict": v} for v in ("yes", "no")] + \
            [{"id": "u", "item": "x", "label": "no", "verdict": None}]
    s = m.summarize(calls)["x"]
    assert s["undecided_cases"] == 2 and (s["tp"], s["fp"], s["fn"], s["tn"]) == (0, 0, 0, 0)


def test_committed_corpus_matches_the_builder():
    spec = importlib.util.spec_from_file_location("build_llm_item_corpus", ROOT / "scripts" / "build_llm_item_corpus.py")
    b = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(b)
    committed = [json.loads(l) for l in CORPUS.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert committed == list(b.rows())
