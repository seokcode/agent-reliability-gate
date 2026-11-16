"""#248: calibration script math (no model calls) and the committed calibration rows carry no log text."""
import importlib.util
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("calibrate_evidence", ROOT / "scripts" / "calibrate_evidence.py")
ce = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ce)


def test_auc_known_values():
    assert ce.auc([0.9, 0.8, 0.1], [1, 1, 0]) == 1.0
    assert ce.auc([0.1, 0.9], [1, 0]) == 0.0
    assert ce.auc([0.5, 0.5], [1, 0]) == 0.5
    assert ce.auc([0.5], [1]) is None


def test_combined_is_the_product_combination():
    from arg import evidence as ev
    assert ce.combined(1.0, 0.0, 0.7) == ev.combine(1.0, 0.0, {"w_rule": 0.7, "w_judge": 0.3})
    assert ce.combined(None, 0.4, 0.7) == 0.4 and ce.combined(0.6, None, 0.7) == 0.6 and ce.combined(None, None, 0.7) is None
    assert ce.combined(None, 0.4, 1.0) is None              # w_judge 0: the judge alone does not count


def test_committed_rows_have_only_ids_and_scores():
    rows = [json.loads(l) for l in (ROOT / "data" / "calibration" / "evidence_logsage_2026-11-16.jsonl").read_text().splitlines() if l.strip()]
    assert len(rows) == 91 and all(set(r) == {"id", "rule", "judge", "y"} for r in rows)
    sweep = {s["w_rule"]: s for s in ce.sweep(rows)}
    assert 0.58 < sweep[0.7]["auc"] < 0.61                  # the documented result
