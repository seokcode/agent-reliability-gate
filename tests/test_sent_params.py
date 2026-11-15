"""#191: record what was actually sent (after 400-driven tweaks) and which model answered; a different judge
snapshot makes two runs incomparable."""
from __future__ import annotations

import copy
import io
import json
import pathlib
import urllib.error

import jsonschema
import pytest

from arg import adapter, common, compare as cp, policy as pol

FX = pathlib.Path(__file__).parent / "fixtures"
SCHEMA = json.loads((pathlib.Path(adapter.__file__).parent / "schema" / "arg-result.schema.json").read_text(encoding="utf-8"))


class _Resp:
    def __init__(self, body, headers=None):
        self._b, self.headers = json.dumps(body).encode(), headers or {}

    def read(self, *a):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _ok(model_id):
    return {"model": model_id, "choices": [{"message": {"content": "oom_killed"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2}}


@pytest.fixture
def gateway(monkeypatch):
    sent = []
    state = {"reject_temperature": False, "model_id": "vendor-model-2026-10-01"}

    def fake_req(path, body, method):
        sent.append(copy.deepcopy(body))
        if state["reject_temperature"] and "temperature" in body:
            raise urllib.error.HTTPError("u", 400, "Bad Request", {},
                                         io.BytesIO(b'{"error": "Unsupported parameter: temperature is not supported with this model"}'))
        return _Resp(_ok(state["model_id"]))
    monkeypatch.setattr(common, "_req", fake_req)
    monkeypatch.setattr(common, "_LEARNED", {})
    return sent, state


def test_sent_params_reflect_the_retry_not_the_request(gateway):
    sent, state = gateway
    state["reject_temperature"] = True
    r = common.call_llm("alias-model", "hi", temperature=0.0, max_tokens=50)
    assert "temperature" not in r["sent_params"]                 # it was dropped on retry: the run used the provider default
    assert r["sent_params"]["max_tokens"] == 50 and "messages" not in r["sent_params"]
    assert r["applied_tweaks"] == ["no_temperature"]
    assert r["response_model"] == "vendor-model-2026-10-01"


def test_extra_body_is_recorded(gateway, monkeypatch):
    monkeypatch.setenv("ARG_EXTRA_BODY", '{"reasoning_effort": "low"}')
    r = common.call_llm("alias-model", "hi")
    assert r["sent_params"]["reasoning_effort"] == "low" and r["applied_tweaks"] == []


def _raw(agent_models, judge_models, sent=None):
    calls = [{"case_id": f"c{i}", "rep": 1, "gen_name": f"g{i}", "text": "oom_killed", "latency_ms": 100, "cost_header": None,
              "category": "infra", "prompt_tokens": 10, "completion_tokens": 5, "label": "oom_killed",
              "response_model": m, "sent_params": sent or {"temperature": 0.0, "max_tokens": 120}, "applied_tweaks": [],
              "judge_scores": {"correctness": {"score": 1.0}}} for i, m in enumerate(agent_models)]
    return {"config": {"ref": "base", "cases_file": "x", "cases_digest": "d", "dataset_id": "ci", "model": "alias", "prompt": "p",
                       "prompt_id": "p", "repeats": 1, "n_cases": len(calls), "judge_model": "judge", "runner": "deepeval",
                       "max_tokens": 120, "temperature": 0.0, "agent_price_registered": False,
                       "created_at": "2026-10-27T00:00:00Z", "run_id": "r1"},
            "calls": calls,
            "judge_usage": {"calls": 2, "cost": 0.0, "cost_known": True, "response_models": judge_models,
                            "sent_params": [{"temperature": 0.0, "max_tokens": 900}], "applied_tweaks": []}}


def test_result_records_sent_params_and_response_models():
    doc = adapter.convert(_raw(["snap-a", "snap-a"], ["judge-snap-1"]), "base", "r1")
    ag, ev = doc["run"]["agent"], doc["run"]["evaluator"]
    assert ag["response_models"] == ["snap-a"] and ag["sent_params"] == [{"temperature": 0.0, "max_tokens": 120}]
    assert ev["judge_response_models"] == ["judge-snap-1"] and ev["judge_sent_params"] == [{"temperature": 0.0, "max_tokens": 900}]
    jsonschema.validate(doc, SCHEMA)


def test_dropped_temperature_is_visible_in_the_result():
    doc = adapter.convert(_raw(["snap-a"], ["j"], sent={"max_completion_tokens": 120}), "base", "r1")
    assert doc["run"]["agent"]["sent_params"] == [{"max_completion_tokens": 120}]
    assert doc["run"]["agent"]["params"]["temperature"] == 0.0        # what was requested stays, next to what was sent


def _fixture_with_judge(models):
    d = json.loads((FX / "base.json").read_text(encoding="utf-8"))
    if models is not None:
        d["run"]["evaluator"]["judge_response_models"] = models
    return d


def test_different_judge_snapshot_is_not_comparable_and_the_gate_fails():
    out = cp.compare(_fixture_with_judge(["judge-2026-09"]), _fixture_with_judge(["judge-2026-11"]))
    comp = out["comparison"]["comparability"]
    assert comp["comparable"] is False and any("판정 모델 식별자" in r for r in comp["reasons"])
    spec = {"version": 1, "name": "t", "require_comparable": True,
            "approval": {"dataset_digest": out["head"]["dataset"]["digest"], "thresholds_approved": True},
            "rules": [{"metric": "correctness", "max_drop_pp": 3.0}]}
    assert pol.decide(out, pol.load(spec))["decision"] == "fail"


def test_agent_snapshot_change_is_what_we_compare_so_it_does_not_block():
    b, h = _fixture_with_judge(["j"]), _fixture_with_judge(["j"])
    b["run"]["agent"]["response_models"], h["run"]["agent"]["response_models"] = ["agent-old"], ["agent-new"]
    assert cp.compare(b, h)["comparison"]["comparability"]["comparable"] is True


def test_unknown_judge_identity_on_one_side_is_noted_not_blocked():
    out = cp.compare(_fixture_with_judge(None), _fixture_with_judge(["judge-2026-11"]))
    assert out["comparison"]["comparability"]["comparable"] is True
    assert any("판정 모델 식별자" in a for a in out["comparison"]["advisory"])


def test_secrets_in_extra_body_are_not_recorded(gateway, monkeypatch):
    monkeypatch.setenv("ARG_EXTRA_BODY", '{"api_key": "sk-secret", "extra_headers": {"Authorization": "Bearer x"}, "seed": 7}')
    r = common.call_llm("alias-model", "hi")
    assert r["sent_params"]["seed"] == 7 and "sk-secret" not in json.dumps(r) and "Bearer" not in json.dumps(r)
    assert sorted(r["sent_params"]["_other_keys"]) == ["api_key", "extra_headers"]


def test_partially_overlapping_judge_ids_warn_instead_of_blocking():
    out = cp.compare(_fixture_with_judge(["judge-a"]), _fixture_with_judge(["judge-a", "judge-fallback"]))
    assert out["comparison"]["comparability"]["comparable"] is True
    assert any("일부만 같다" in a for a in out["comparison"]["advisory"])
