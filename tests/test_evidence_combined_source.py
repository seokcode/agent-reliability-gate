"""#199: evidence_combined mixes the rule score with the LLM judge score, so its source must say what actually went in."""
from __future__ import annotations

import json
import pathlib

import jsonschema
import pytest

from arg import adapter, evidence

SCHEMA = json.loads((pathlib.Path(adapter.__file__).parent / "schema" / "arg-result.schema.json").read_text(encoding="utf-8"))


def _raw(judge_evidence):
    calls = []
    for cid in ("c1", "c2"):
        calls.append({
            "case_id": cid, "rep": 1, "gen_name": f"gen-{cid}", "text": "oom_killed",
            "latency_ms": 100, "cost_header": None, "category": "infra",
            "prompt_tokens": 10, "completion_tokens": 5, "label": "oom_killed",
            "judge_scores": {"correctness": {"score": 1.0}, "evidence": {"score": judge_evidence[cid]}},
        })
    return {
        "config": {"ref": "base", "cases_file": "x", "cases_digest": "d", "dataset_id": "ci",
                   "model": "m", "prompt": "p", "prompt_id": "p", "repeats": 1, "n_cases": 2,
                   "judge_model": "judge", "runner": "deepeval", "max_tokens": 120, "temperature": 0.0,
                   "agent_price_registered": False, "created_at": "2026-10-27T00:00:00Z", "run_id": "r1"},
        "calls": calls,
        "judge_usage": {"calls": 2, "cost": 0.0, "cost_known": True},
    }


def _convert(monkeypatch, rule, judge):
    monkeypatch.setattr(evidence, "rule_score", lambda text, log: rule)
    return adapter.convert(_raw(judge), "base", "r1")


def _case_metric(doc, cid):
    case = next(c for c in doc["cases"] if c["case_id"] == cid)
    return next(m for m in case["metrics"] if m["name"] == "evidence_combined")


def _summary(doc):
    return next(m for m in doc["summary"]["metrics"] if m["name"] == "evidence_combined")


def test_rule_and_judge_together_are_labelled_as_both(monkeypatch):
    doc = _convert(monkeypatch, 0.5, {"c1": 0.8, "c2": 0.6})
    assert _case_metric(doc, "c1")["source"] == "rule+llm_judge"
    s = _summary(doc)
    assert s["source"] == "rule+llm_judge" and s["judge_share"] == 1.0
    jsonschema.validate(doc, SCHEMA)


def test_judge_missing_falls_back_to_rule_only_and_says_so(monkeypatch):
    doc = _convert(monkeypatch, 0.5, {"c1": None, "c2": 0.6})
    assert _case_metric(doc, "c1")["source"] == "rule"
    assert _case_metric(doc, "c2")["source"] == "rule+llm_judge"
    assert _summary(doc)["judge_share"] == 0.5
    jsonschema.validate(doc, SCHEMA)


def test_rule_missing_means_judge_only(monkeypatch):
    doc = _convert(monkeypatch, None, {"c1": 0.8, "c2": 0.8})
    assert _case_metric(doc, "c1")["source"] == "llm_judge"
    assert _summary(doc)["source"] == "llm_judge"


def test_nothing_measured_is_missing_not_rule(monkeypatch):
    doc = _convert(monkeypatch, None, {"c1": None, "c2": None})
    m = _case_metric(doc, "c1")
    assert m["availability"] == "missing" and m["source"] == "not_applicable"
    assert _summary(doc)["judge_share"] is None


@pytest.mark.parametrize("name,expected", [("evidence_rule", "rule"), ("evidence", "llm_judge")])
def test_other_evidence_metrics_keep_their_single_source(monkeypatch, name, expected):
    doc = _convert(monkeypatch, 0.5, {"c1": 0.8, "c2": 0.6})
    assert next(m for m in doc["summary"]["metrics"] if m["name"] == name)["source"] == expected
