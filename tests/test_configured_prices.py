"""#45: configured price table -> estimated cost when the gateway sends no cost header."""
import copy
import json
import pathlib

import pytest

from arg import adapter, common as ac, compare as cp, prices

FX = pathlib.Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _fresh_prices(monkeypatch):
    monkeypatch.setattr(prices, "_configured", None)
    yield
    prices._configured = None


def test_bundled_table_has_upstage_models_with_source():
    import yaml
    data = yaml.safe_load((pathlib.Path(prices.__file__).with_name("prices.yaml")).read_text(encoding="utf-8"))
    for m in ("solar-pro4", "solar-mini4"):
        assert data["models"][m]["source"].startswith("https://") and data["models"][m]["checked"]


def test_estimate_uses_per_million_prices():
    # solar-pro4: $0.15 in / $0.60 out per 1M
    assert ac.estimate_cost("solar-pro4", 1_000_000, 0) == pytest.approx(0.15)
    assert ac.estimate_cost("solar-pro4", 400, 30) == pytest.approx((400 * 0.15 + 30 * 0.60) / 1e6)


def test_unknown_model_stays_unknown_not_zero():
    assert ac.estimate_cost("no-such-model", 100, 100) is None
    assert ac.price_known("no-such-model") is False or ac.price_registered("no-such-model")


def test_override_file_and_bad_rows(tmp_path, monkeypatch):
    f = tmp_path / "p.yaml"
    f.write_text("models:\n  m1: {input_per_1m: 1, output_per_1m: 2}\n  bad: {input_per_1m: x}\n  neg: {input_per_1m: -1, output_per_1m: 1}\n",
                 encoding="utf-8")
    monkeypatch.setenv("ARG_PRICES_FILE", str(f))
    assert ac.estimate_cost("m1", 1_000_000, 1_000_000) == pytest.approx(3.0)
    assert ac.estimate_cost("bad", 1, 1) is None and ac.estimate_cost("neg", 1, 1) is None
    assert ac.estimate_cost("solar-pro4", 1, 1) is None      # override replaces the bundled table


def _raw(configured=True, header=None, estimate=1e-4):
    calls = []
    for rep in (1, 2):
        calls.append({"case_id": "c1", "rep": rep, "text": "other\nEvidence: x", "label": "other", "label_mode": "first_line",
                      "prompt_tokens": 400, "completion_tokens": 30, "cost_header": header, "cost_estimate": estimate,
                      "latency_ms": 10.0, "case_latency_ms": 10.0, "category": "other",
                      "judge_scores": {"correctness": {"score": 1.0, "success": True, "reason": "", "error": None}}})
    cfg = {"cases_file": "x.jsonl", "cases_digest": "d" * 16, "dataset_id": "x", "n_cases": 1, "model": "solar-pro4",
           "prompt": "ci_full", "prompt_digest": "p" * 16, "repeats": 2, "temperature": 0.0, "max_tokens": 120,
           "judge_model": None, "agent_price_registered": False, "agent_price_configured": configured,
           "max_input_chars": 30000, "runner": "deepeval", "run_id": "r1", "ref": "head", "created_at": "2026-11-16T00:00:00Z"}
    return {"config": cfg, "calls": calls, "judge_usage": {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost": 0.0,
                                                             "cost_known": True}}


def test_adapter_marks_configured_cost_as_estimated():
    doc = adapter.convert(_raw(), "head", "r1", trace_lookup=None, route=False)
    u = doc["summary"]["usage"]
    assert u["cost_status"] == "estimated" and u["avg_cost_per_call"] == pytest.approx(1e-4)
    assert doc["cases"][0]["usage"]["cost_status"] == "estimated"
    assert doc["cases"][0]["usage"]["cost_source"] == "configured_price"


def test_adapter_keeps_unknown_without_configured_price():
    doc = adapter.convert(_raw(configured=False), "head", "r1", trace_lookup=None, route=False)
    assert doc["summary"]["usage"]["cost_status"] == "unknown_price"
    assert doc["summary"]["usage"]["avg_cost_per_call"] is None


def test_compare_says_cost_is_estimated():
    b = json.loads((FX / "base.json").read_text(encoding="utf-8"))
    h = copy.deepcopy(b)
    h["summary"].setdefault("usage", {})["cost_status"] = "estimated"
    assert any("설정 단가" in a for a in cp.build(b, h)["advisory"])


def test_gateway_counts_configured_price_as_known(monkeypatch):
    # Upstage has no LiteLLM /model/info; models in prices.yaml are estimated, not "unmeasured" (run submit warning).
    from arg.adapters import model_gateway as mg
    monkeypatch.setattr(ac, "price_registered", lambda m: False)
    gw = mg.HttpModelGateway("https://gw.invalid")
    known = next(iter(ac.configured_prices()))
    assert gw.price_registered(known) is True
    assert gw.price_registered("no-such-model-xyz") is False
    assert mg.HttpModelGateway("").price_registered(known) is False      # no gateway configured
