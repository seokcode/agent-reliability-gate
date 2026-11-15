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


# ---------------------------------------------------------------- runner end-to-end with a fake gateway (real DeepEval, no network)
def _run_cases(tmp_path):
    cases = [{"id": f"c{i}", "evidence": "Run npm test\nFAIL a.test.ts\nError: Process completed with exit code 1.",
              "expected_root_cause": "test_failure", "category": "test_failure"} for i in range(3)]
    p = tmp_path / "cases.jsonl"
    p.write_text("\n".join(json.dumps(c) for c in cases), encoding="utf-8")
    (tmp_path / "labels.json").write_text(json.dumps(["test_failure", "other"]), encoding="utf-8")
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "p.txt").write_text("classify: {evidence}", encoding="utf-8")
    return p


def _gateway(judge_finish):
    def fake(model, prompt, temperature, max_tokens, **kw):
        if model == "judge":
            text = '{"steps": ["s"], "score": 8, "reason": "quoted"}' if judge_finish == "stop" else '{"steps": ["s"], "sco'
            return {"text": text, "prompt_tokens": 9, "completion_tokens": 9, "cost_header": None, "finish_reason": judge_finish,
                    "latency_ms": 1.0, "litellm_call_id": "j", "sent_params": {"max_tokens": max_tokens}, "applied_tweaks": [],
                    "response_model": "judge-snap"}
        return {"text": "test_failure\nEvidence: FAIL a.test.ts", "prompt_tokens": 5, "completion_tokens": 5, "cost_header": None,
                "finish_reason": "stop", "latency_ms": 1.0, "litellm_call_id": "a", "sent_params": {"max_tokens": max_tokens},
                "applied_tweaks": [], "response_model": "agent-snap"}
    return fake


def test_truncated_judge_responses_do_not_abort_the_run_and_are_reported(tmp_path, monkeypatch):
    from arg import common as ac
    monkeypatch.setattr(ac, "call_llm", _gateway("length"))
    monkeypatch.setattr(ac, "price_registered", lambda m: False)
    cases = _run_cases(tmp_path)
    with pytest.raises(runner.JudgeRunError, match="모든 판정"):
        # every judge call truncated: no usable evidence score at all -> the run fails loudly instead of reporting zeros
        runner.run("agent", "p", str(cases), repeats=1, workers=1, judge="judge", prompts_dir=str(tmp_path / "prompts"),
                   log=lambda m: None, cross_judge="none")


def test_partial_judge_failures_are_kept_as_case_errors(tmp_path, monkeypatch):
    from arg import common as ac
    state = {"n": 0}
    good, bad = _gateway("stop"), _gateway("length")

    def mixed(model, prompt, temperature, max_tokens, **kw):
        if model == "judge":
            state["n"] += 1
            return (bad if state["n"] == 1 else good)(model, prompt, temperature, max_tokens, **kw)
        return good(model, prompt, temperature, max_tokens, **kw)
    monkeypatch.setattr(ac, "call_llm", mixed)
    monkeypatch.setattr(ac, "price_registered", lambda m: False)
    raw = runner.run("agent", "p", str(_run_cases(tmp_path)), repeats=1, workers=1, judge="judge",
                     prompts_dir=str(tmp_path / "prompts"), log=lambda m: None, cross_judge="none")
    assert raw["judge_usage"]["truncated"] >= 1
    doc = adapter.convert(raw, "head", "r1", trace_lookup=None)
    ev = doc["run"]["evaluator"]
    assert 0 < ev["judge_error_rate"] < 1 and ev["judge_response_models"] == ["judge-snap"]
    assert doc["run"]["agent"]["response_models"] == ["agent-snap"]


def test_cli_reports_judge_run_error_without_traceback(tmp_path, monkeypatch, capsys):
    from arg import common as ac
    from arg.cli import main
    monkeypatch.setattr(ac, "call_llm", _gateway("length"))
    monkeypatch.setattr(ac, "price_registered", lambda m: False)
    cases = _run_cases(tmp_path)
    rc = main(["run", "--ref", "head", "--model", "agent", "--prompt", "p", "--cases", str(cases), "--prompts-dir", str(tmp_path / "prompts"),
               "--repeats", "1", "--workers", "1", "--judge", "judge", "--cross-judge", "none", "--no-trace", "--out", str(tmp_path / "o.json")])
    err = capsys.readouterr().err
    assert rc == 1 and "판정을 하나도 쓸 수 없어" in err and "Traceback" not in err and not (tmp_path / "o.json").exists()
