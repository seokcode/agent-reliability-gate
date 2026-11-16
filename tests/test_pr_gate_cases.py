"""PR gate dataset (48 cases): balanced labels, keeps the 24 reviewed cases unchanged, matches its builder."""
import importlib.util
import json
import pathlib
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parents[1]
CASES = ROOT / "data" / "ci" / "pr_gate_cases.jsonl"


def _rows(p):
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def test_48_balanced_cases_with_known_labels():
    rows = _rows(CASES)
    labels = set(json.loads((ROOT / "data" / "ci" / "labels.json").read_text(encoding="utf-8")))
    assert len(rows) == 48 and len({r["id"] for r in rows}) == 48
    assert set(Counter(r["expected_root_cause"] for r in rows).values()) == {6}
    assert all(r["expected_root_cause"] in labels and r["category"] == r["expected_root_cause"] for r in rows)


def test_reviewed_cases_are_kept_and_new_ones_are_marked_provisional():
    rows, old = _rows(CASES), _rows(ROOT / "data" / "ci" / "ci_failure_cases.jsonl")
    assert rows[:24] == old
    assert all(r["status"] == "provisional" and "not a human" in r["reviewed_by"] for r in rows[24:])


def test_committed_file_matches_the_builder():
    spec = importlib.util.spec_from_file_location("b", ROOT / "scripts" / "build_pr_gate_cases.py")
    b = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(b)
    assert _rows(CASES) == b.rows()
