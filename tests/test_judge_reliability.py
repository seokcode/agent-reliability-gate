"""#192: judge calls that are truncated or unparsable must be counted, kept out of the scores and flagged."""
from __future__ import annotations

import copy
import json
import pathlib
import threading

import pytest
from pydantic import BaseModel

from arg import adapter, compare as cp, matrix, runner

FX = pathlib.Path(__file__).parent / "fixtures"


class Verdict(BaseModel):
    score: int
    reason: str


def _usage():
    return {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost": 0.0, "cost_known": True, "truncated": 0, "parse_fail": 0}


def _resp(text, finish="stop"):
    return {"text": text, "prompt_tokens": 3, "completion_tokens": 4, "cost_header": None, "finish_reason": finish}


def test_complete_json_is_parsed_and_counted():
    u = _usage()
    v = runner.judge_output(_resp('ok {"score": 1, "reason": "quoted line"}'), Verdict, u, threading.Lock())
    assert v.score == 1 and u == {**_usage(), "truncated": 0, "parse_fail": 0}


def test_truncated_response_is_never_parsed_even_if_a_prefix_looks_like_json():
    u = _usage()
    # A cut-off answer whose first object happens to be valid JSON: it must not be accepted as the verdict.
    with pytest.raises(runner.JudgeOutputError, match="잘렸다"):
        runner.judge_output(_resp('{"score": 0, "reason": "x"} and then the real answer is {"score": 1, "rea', "length"), Verdict, u, threading.Lock())
    assert u["truncated"] == 1 and u["parse_fail"] == 0


def test_malformed_json_counts_as_parse_failure():
    u = _usage()
    with pytest.raises(runner.JudgeOutputError, match="형식"):
        runner.judge_output(_resp("score: high"), Verdict, u, threading.Lock())
    assert u["parse_fail"] == 1 and u["truncated"] == 0


def test_text_mode_returns_text_and_still_counts_truncation():
    u = _usage()
    assert runner.judge_output(_resp("free text", "length"), None, u, threading.Lock()) == "free text"
    assert u["truncated"] == 1


def _raw(errors, judge_usage):
    calls = []
    for i, err in enumerate(errors):
        calls.append({"case_id": f"c{i}", "rep": 1, "gen_name": f"g{i}", "text": "oom_killed", "latency_ms": 100, "cost_header": None,
                      "category": "infra", "prompt_tokens": 10, "completion_tokens": 5, "label": "oom_killed",
                      "judge_scores": {"correctness": {"score": 1.0},
                                       "evidence": {"score": None if err else 0.8, "error": err}}})
    return {"config": {"ref": "base", "cases_file": "x", "cases_digest": "d", "dataset_id": "ci", "model": "m", "prompt": "p",
                       "prompt_id": "p", "repeats": 1, "n_cases": len(errors), "judge_model": "judge", "runner": "deepeval",
                       "max_tokens": 120, "temperature": 0.0, "agent_price_registered": False,
                       "created_at": "2026-10-27T00:00:00Z", "run_id": "r1"},
            "calls": calls, "judge_usage": judge_usage}


def test_result_reports_judge_rates():
    ju = {**_usage(), "calls": 10, "truncated": 2, "parse_fail": 1}
    doc = adapter.convert(_raw(["truncated", None, None, None], ju), "base", "r1")
    ev = doc["run"]["evaluator"]
    assert ev["judge_truncated_rate"] == 0.2 and ev["judge_parse_fail_rate"] == 0.1
    assert ev["judge_error_rate"] == 0.25                      # 1 of 4 judged cases has an evidence error
    import jsonschema
    jsonschema.validate(doc, json.loads((pathlib.Path(adapter.__file__).parent / "schema" / "arg-result.schema.json").read_text(encoding="utf-8")))


def test_old_results_without_counters_report_unknown_not_zero():
    ju = {"calls": 4, "prompt_tokens": 1, "completion_tokens": 1, "cost": 0.0, "cost_known": True}     # raw from before #192
    ev = adapter.convert(_raw([None] * 4, ju), "base", "r1")["run"]["evaluator"]
    assert ev["judge_truncated_rate"] is None and ev["judge_parse_fail_rate"] is None and ev["judge_error_rate"] == 0.0


def _doc_with_judge_errors(rate):
    d = json.loads((FX / "base.json").read_text(encoding="utf-8"))
    d = copy.deepcopy(d)
    d["run"]["evaluator"]["judge_error_rate"] = rate
    return d


def test_compare_flags_unreliable_judge_metrics():
    b, h = _doc_with_judge_errors(0.0), _doc_with_judge_errors(0.30)
    out = cp.compare(b, h)
    rel = out["comparison"]["judge_reliability"]
    assert rel["unreliable"] is True and rel["head"]["judge_error_rate"] == 0.30
    assert any("신뢰 불가" in a for a in out["comparison"]["advisory"])
    ok = cp.compare(b, _doc_with_judge_errors(0.01))["comparison"]["judge_reliability"]
    assert ok["unreliable"] is False


def test_matrix_notes_unreliable_judge():
    res = matrix.build([_doc_with_judge_errors(0.0), _doc_with_judge_errors(0.5)])
    assert any("판정" in n and "신뢰 불가" in n for n in res["notes"])
