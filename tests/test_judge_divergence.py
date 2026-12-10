"""#337: per-case view of what the main and cross judges concluded, where they diverged, and the PR comment summary."""
from __future__ import annotations

import json
import pathlib

from arg import adapter, ci_gate as cg, compare as cp
from arg.api.results import slim

from .test_ci_gate import FakeServer

FX = pathlib.Path(__file__).parent / "fixtures"


def raw_with_cross(pairs):
    """pairs: (case_id, rep, main_success, cross_success or None, judge_recheck or None)."""
    calls = []
    for i, (cid, rep, main, cross, recheck) in enumerate(pairs):
        c = {"case_id": cid, "rep": rep, "gen_name": f"g{i}", "text": "oom_killed", "latency_ms": 100, "cost_header": None,
             "category": "permission_denied", "prompt_tokens": 10, "completion_tokens": 5, "label": "oom_killed",
             "judge_scores": {"correctness": {"score": 1.0}, "evidence": {"score": 0.8 if main else 0.2, "success": main}}}
        if cross is not None:
            c["judge_cross_scores"] = {"evidence": {"score": 0.8 if cross else 0.2, "success": cross}}
            c["cross_disagree"] = main != cross
        if recheck:
            c["judge_recheck"] = recheck
            c["cross_disagree"] = not recheck["resolved"]
        calls.append(c)
    return {"config": {"ref": "head", "cases_file": "x", "cases_digest": "d", "dataset_id": "ci", "model": "m", "prompt": "p", "repeats": 2,
                       "n_cases": len(calls), "judge_model": "main-j", "runner": "deepeval", "max_tokens": 120, "temperature": 0.0,
                       "agent_price_registered": False, "created_at": "2026-12-10T00:00:00Z", "run_id": "r1",
                       "cross_judge_model": "cross-j", "cross_status": "ok", "cross_recheck": True},
            "calls": calls, "judge_usage": {"calls": len(calls), "prompt_tokens": 1, "completion_tokens": 1, "cost": 0.0, "cost_known": True}}


RESOLVED = {"triggered": True, "main_initial": True, "cross_initial": False, "main_final": False, "cross_final": False,
            "resolved": True, "final": False, "error": None}
PERSISTED = {"triggered": True, "main_initial": False, "cross_initial": True, "main_final": False, "cross_final": True,
             "resolved": False, "final": None, "error": "SECRET upstream error text"}

PAIRS = [("agree", 1, True, True, None), ("agree", 2, True, True, None),
         ("settled", 1, True, False, RESOLVED), ("settled", 2, True, True, None),
         ("split", 1, False, True, PERSISTED),
         ("main-only", 1, True, None, None)]


def head_doc():
    return adapter.convert(raw_with_cross(PAIRS), "head", "r1")


def test_result_records_both_verdicts_only_for_cross_judged_calls():
    doc = head_doc()
    adapter.validate(doc)
    got = {(c["case_id"], c["repeat_index"]): c.get("judge_verdicts") for c in doc["cases"]}
    assert got[("settled", 1)] == {"main": True, "cross": False}
    assert got[("agree", 1)] == {"main": True, "cross": True}
    assert got[("main-only", 1)] is None


def test_divergence_lists_diverged_cases_with_each_models_conclusion():
    d = cp.judge_divergence(head_doc())
    assert d["models"] == [{"role": "main", "model": "main-j", "pass_rate": 0.8}, {"role": "cross", "model": "cross-j", "pass_rate": 0.8}]
    assert d["n"] == 5 and d["small_sample"] is True and d["n_diverged"] == 2 and d["complete"] is True
    by_id = {c["case_id"]: c for c in d["cases"]}
    assert set(by_id) == {"settled", "split"}
    assert by_id["settled"]["verdicts"] == [{"repeat_index": 1, "main": "pass", "cross": "fail", "recheck": "fail"}]
    assert by_id["settled"]["conclusion"] == "fail"
    assert by_id["split"]["verdicts"] == [{"repeat_index": 1, "main": "fail", "cross": "pass", "recheck": "unresolved"}]
    assert by_id["split"]["conclusion"] == "unresolved"


def test_stored_summary_keeps_the_same_view_without_error_text():
    stored = slim(head_doc())
    assert "SECRET" not in json.dumps(stored)
    assert cp.judge_divergence(stored) == cp.judge_divergence(head_doc())


def test_old_stored_result_without_verdicts_is_marked_incomplete():
    stored = slim(head_doc())
    for c in stored["cases"]:
        c.pop("judge_verdicts", None)
        c.pop("judge_recheck", None)
    d = cp.judge_divergence(stored)
    # only the human-review routing reason survives: the case is still listed, the verdicts are unknown (not guessed)
    assert d["complete"] is False
    assert [c["case_id"] for c in d["cases"]] == ["split"]
    assert d["cases"][0]["verdicts"] == [{"repeat_index": 1, "main": None, "cross": None, "recheck": None}]


def test_without_cross_judge_there_is_nothing_to_compare():
    d = cp.judge_divergence(json.loads((FX / "head.json").read_text(encoding="utf-8")))
    assert d["n"] == 0 and d["n_diverged"] == 0 and d["cases"] == [] and d["complete"] is True
    assert [m["role"] for m in d["models"]] == ["main"]


def test_pr_comment_shows_diverged_case_count_and_sample_size():
    base = json.loads((FX / "base.json").read_text(encoding="utf-8"))
    res = cg.evaluate(FakeServer(), "p", "d", "pol", base, head_doc())
    md = cg.markdown(res, "https://arg.example", "p", "a" * 40, "b" * 40)
    assert "판정 모델이 갈린 케이스: 2건" in md and "n=5" in md and "표본이 작아" in md
    assert "/v1/projects/p/comparisons/cmp-1/judges" in md


def test_pr_comment_has_no_divergence_line_without_cross_judge():
    base = json.loads((FX / "base.json").read_text(encoding="utf-8"))
    head = json.loads((FX / "head.json").read_text(encoding="utf-8"))
    md = cg.markdown(cg.evaluate(FakeServer(), "p", "d", "pol", base, head), "https://arg.example", "p", "a" * 40, "b" * 40)
    assert "갈린 케이스" not in md
