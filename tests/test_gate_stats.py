"""#169: gate operating metrics — decision ratios and reasons over a period."""
import datetime as dt
import json

import pytest

from arg import cli, gate_stats as gs

T = dt.datetime(2026, 11, 16, tzinfo=dt.timezone.utc)


def _gate(decision, *reasons, enforced=True):
    return {"decision": decision, "reasons": [{"rule": r, "severity": s, "message": "", "enforced": enforced} for s, r in reasons]}


def test_counts_ratios_and_enforced_reasons_only():
    recs = [gs.record_from_gate(_gate("not_ready", ("not_ready", "approval.thresholds"), ("warn", "metric.cost")), T),
            gs.record_from_gate(_gate("not_ready", ("not_ready", "approval.dataset")), T),
            gs.record_from_gate(_gate("fail", ("fail", "metric.correctness")), T, overridden=True),
            gs.record_from_gate(_gate("pass"), T)]
    # an unapproved threshold breach is advisory (enforced=false) and must not be counted as a reason
    recs.append(gs.record_from_gate({"decision": "not_ready", "reasons": [
        {"rule": "approval.thresholds", "severity": "not_ready", "enforced": True},
        {"rule": "metric.correctness", "severity": "fail", "enforced": False}]}, T))
    s = gs.summarize(recs)
    assert s["n"] == 5 and s["decisions"] == {"pass": 1, "warn": 0, "fail": 1, "not_ready": 3}
    assert s["blocked_ratio"] == pytest.approx(0.8) and s["overridden"] == 1
    assert s["reasons"]["not_ready"] == {"approval.thresholds": 2, "approval.dataset": 1}
    assert s["reasons"]["fail"] == {"metric.correctness": 1}


def test_period_filter_and_empty():
    old = gs.record_from_gate(_gate("fail", ("fail", "x")), T - dt.timedelta(days=40))
    new = gs.record_from_gate(_gate("pass"), T)
    s = gs.summarize([old, new], since=T - dt.timedelta(days=7))
    assert s["n"] == 1 and s["decisions"]["pass"] == 1
    assert gs.summarize([])["ratios"]["pass"] is None
    assert gs.markdown(gs.summarize([])) == "기간 안의 판정이 없다."


def test_pr_check_not_run_items_are_counted():
    doc = {"checklist": {"name": "default"}, "decision": "not_ready", "items": [
        {"id": "sec_llm_review", "status": "not_run", "severity": "warn"},
        {"id": "code_conflict", "status": "fail", "severity": "fail"},
        {"id": "x", "status": "pass", "severity": "warn"}]}
    s = gs.summarize([gs.record_from_pr_check(doc, T)])
    assert s["not_run"] == {"sec_llm_review": 1} and s["reasons"]["fail"] == {"code_conflict": 1}


def test_bad_decision_rejected():
    with pytest.raises(gs.StatsError):
        gs.record_from_gate({"decision": "maybe"}, T)


def test_cli_reads_gate_and_pr_check_files_and_skips_others(tmp_path, capsys):
    (tmp_path / "g1.json").write_text(json.dumps(_gate("not_ready", ("not_ready", "approval.thresholds"))), encoding="utf-8")
    (tmp_path / "p1.json").write_text(json.dumps({"checklist": {}, "decision": "pass", "items": []}), encoding="utf-8")
    (tmp_path / "junk.json").write_text("{}", encoding="utf-8")
    assert cli.main(["gate-stats", str(tmp_path), "--format", "json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["n"] == 2 and out["by_kind"] == {"gate": 1, "pr_check": 1} and out["skipped_files"] == 1


def test_outcome_rates_use_marked_decisions_only():
    recs = [gs.record_from_gate(_gate("fail", ("fail", "m")), T, outcome="false_positive"),
            gs.record_from_gate(_gate("fail", ("fail", "m")), T, outcome="correct"),
            gs.record_from_gate(_gate("fail", ("fail", "m")), T),                 # unmarked: not counted as correct
            gs.record_from_gate(_gate("pass"), T, outcome="false_negative")]
    s = gs.summarize(recs)
    assert s["marked"] == 3 and s["unmarked"] == 1
    assert s["false_positive_rate"] == pytest.approx(0.5) and s["false_negative_rate"] == 1.0
    assert "오탐 1건" in gs.markdown(s)


def test_cli_api_mode_requires_project_and_token(monkeypatch):
    monkeypatch.delenv("ARG_API_TOKEN", raising=False)
    assert cli.main(["gate-stats", "--api", "https://arg.example"]) == 2
