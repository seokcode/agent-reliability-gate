"""#187: re-score stored outputs with another judge; agreement between judges."""
import json

import pytest

from arg import common as ac, rejudge as rj


def _judge_digest():
    from arg import prompts
    return prompts.resolve_judge().info()["digest"]


def _raw(scores, rule_rep=None, digest="d", judge_digest="j"):
    calls = []
    for i, s in enumerate(scores):
        c = {"case_id": f"c{i}", "rep": 1, "text": "test_failure\nEvidence: FAIL x", "judge_scores": {"evidence": {"score": s, "success": s >= 0.5}}}
        if rule_rep == i:
            c["label_source"] = "rule"
        calls.append(c)
    return {"config": {"run_id": "r1", "judge_model": "solar-pro4", "cases_digest": digest, "max_input_chars": 30000,
                       "judge_prompt_info": {"digest": judge_digest}}, "calls": calls}


def test_kappa_known_values():
    assert rj.cohen_kappa([True, True, False, False], [True, True, False, False]) == 1.0
    assert rj.cohen_kappa([True, False, True, False], [False, True, False, True]) == -1.0
    assert rj.cohen_kappa([], []) is None
    assert rj.cohen_kappa([True, True], [True, True]) is None          # no variance: kappa undefined, not 1


def test_agreement_between_raw_and_rejudge_outputs():
    left = _raw([0.9, 0.8, 0.2, 0.1])
    right = {"scores": {"c0#r1": {"score": 0.7}, "c1#r1": {"score": 0.3}, "c2#r1": {"score": 0.1}, "c3#r1": {"score": None}}}
    a = rj.agreement(left, right)
    assert a["n"] == 3 and a["only_left"] == 1 and a["agreement"] == pytest.approx(2 / 3)
    assert a["disagreements"] == ["c1#r1"] and a["mean_abs_score_diff"] == pytest.approx((0.2 + 0.5 + 0.1) / 3)


def test_rule_calls_are_not_rejudged():
    assert len(rj._judge_calls(_raw([0.9, 0.8], rule_rep=1))) == 1


def test_rejudge_uses_the_other_judge_on_the_stored_outputs(tmp_path, monkeypatch):
    cases = tmp_path / "cases.jsonl"
    cases.write_text("".join(json.dumps({"id": f"c{i}", "evidence": "FAIL x\nexit 1", "expected_root_cause": "test_failure", "category": "ci"}) + "\n"
                             for i in range(2)), encoding="utf-8")
    seen = []

    def fake(model, prompt, temperature, max_tokens, **kw):
        seen.append(model)
        return {"text": '{"steps": ["s"], "score": 2, "reason": "weak"}', "prompt_tokens": 9, "completion_tokens": 9, "cost_header": None,
                "finish_reason": "stop", "latency_ms": 1.0}
    monkeypatch.setattr(ac, "call_llm", fake)
    raw = _raw([0.9, 0.8], digest=ac.cases_digest(cases), judge_digest=_judge_digest())
    out = rj.rejudge(raw, cases, "other-judge")
    assert set(seen) == {"other-judge"} and out["judge"] == "other-judge" and out["original_judge"] == "solar-pro4"
    assert set(out["scores"]) == {"c0#r1", "c1#r1"} and all(v["score"] is not None for v in out["scores"].values())
    a = rj.agreement(raw, out)
    assert a["n"] == 2 and a["right_pass_rate"] == 0.0


def test_rejudge_refuses_a_different_dataset(tmp_path):
    cases = tmp_path / "cases.jsonl"
    cases.write_text(json.dumps({"id": "zzz", "evidence": "x"}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="cases 파일에 없다"):
        rj.rejudge(_raw([0.9]), cases, "j")


def _cases(tmp_path):
    cases = tmp_path / "cases.jsonl"
    cases.write_text(json.dumps({"id": "c0", "evidence": "FAIL x", "expected_root_cause": "test_failure", "category": "ci"}) + "\n", encoding="utf-8")
    return cases


def _no_model_calls(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("must refuse before calling the judge")
    monkeypatch.setattr(ac, "call_llm", boom)


def test_rejudge_refuses_changed_case_contents_with_same_ids(tmp_path, monkeypatch):
    # Same ids but edited evidence would score different inputs and still report an agreement.
    _no_model_calls(monkeypatch)
    with pytest.raises(ValueError, match="cases 파일 지문"):
        rj.rejudge(_raw([0.9], digest="0000000000000000", judge_digest=_judge_digest()), _cases(tmp_path), "j")


def test_rejudge_refuses_when_original_run_used_another_judge_prompt(tmp_path, monkeypatch):
    _no_model_calls(monkeypatch)
    cases = _cases(tmp_path)
    for jd in ("customized00000", None):
        with pytest.raises(ValueError, match="판정 프롬프트 지문"):
            rj.rejudge(_raw([0.9], digest=ac.cases_digest(cases), judge_digest=jd), cases, "j")


def test_rejudge_fails_when_every_judge_call_failed(tmp_path, monkeypatch):
    # A wrong key or model name must not produce an n=0 "result".
    def fail(*a, **k):
        raise RuntimeError("401 unauthorized")
    monkeypatch.setattr(ac, "call_llm", fail)
    cases = _cases(tmp_path)
    with pytest.raises(rj.JudgeFailed, match="모든 판정 호출이 실패"):
        rj.rejudge(_raw([0.9], digest=ac.cases_digest(cases), judge_digest=_judge_digest()), cases, "j")
