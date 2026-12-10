"""#328: policy `mode` — observe records the real decision but never blocks; enforce (default) is unchanged."""
import copy
import json
import pathlib

import pytest

from arg import ci_gate as cg, cli, compare as cp, gate_stats as gs, policy as pol

FX = pathlib.Path(__file__).parent / "fixtures"
L = lambda n: json.loads((FX / n).read_text(encoding="utf-8"))
REGRESSION = cp.compare(L("base.json"), L("head.json"))       # correctness -13.9%p
IMPROVEMENT = cp.compare(L("base.json"), L("full2b.json"))    # no violation


def spec(**extra):
    return {"version": 1, "name": "t", "approval": {"dataset_digest": None, "thresholds_approved": False},
            "rules": [{"metric": "correctness", "max_drop_pp": 3.0}], **extra}


def test_default_mode_is_enforce_and_blocks_as_before():
    out = pol.decide(REGRESSION, pol.load(spec()))
    assert out["decision"] == "fail" and out["exit_code"] == 1 and out["mode"] == "enforce"


@pytest.mark.parametrize("bad", ["shadow", "", None, 1, True])
def test_unknown_mode_is_rejected(bad):
    with pytest.raises(pol.PolicyError, match="mode"):
        pol.load(spec(mode=bad))


def test_observe_keeps_the_real_decision_but_exits_zero():
    out = pol.decide(REGRESSION, pol.load(spec(mode="observe")))
    assert out["decision"] == "fail" and out["exit_code"] == 0 and out["mode"] == "observe"
    assert any(r["rule"] == "metric.correctness" and r["severity"] == "fail" for r in out["reasons"])


def test_observe_also_unblocks_not_ready_and_not_comparable():
    ready = pol.decide(IMPROVEMENT, pol.load(spec(mode="observe")))
    assert ready["decision"] == "not_ready" and ready["exit_code"] == 0
    bad = pol.decide({"oops": 1}, pol.load(spec(mode="observe")))
    assert bad["decision"] == "fail" and bad["exit_code"] == 0 and bad["mode"] == "observe"


def test_observe_markdown_states_the_real_decision_and_that_nothing_is_blocked():
    md = pol.markdown(pol.decide(REGRESSION, pol.load(spec(mode="observe"))))
    assert "FAIL" in md and "관찰 모드" in md and "차단하지 않" in md
    assert "관찰 모드" not in pol.markdown(pol.decide(REGRESSION, pol.load(spec())))


def test_observe_policy_file_gate_cli_exits_zero_but_writes_the_real_decision(tmp_path):
    import yaml
    (tmp_path / "p.yaml").write_text(yaml.safe_dump(spec(mode="observe")), encoding="utf-8")
    (tmp_path / "c.json").write_text(json.dumps(REGRESSION), encoding="utf-8")
    rc = cli.main(["gate", str(tmp_path / "c.json"), "--policy", str(tmp_path / "p.yaml"), "--out", str(tmp_path / "o.json")])
    out = json.loads((tmp_path / "o.json").read_text(encoding="utf-8"))
    assert rc == 0 and out["decision"] == "fail" and out["mode"] == "observe"


def test_stats_split_observed_decisions_from_enforced_ones():
    import datetime as dt
    t = dt.datetime(2026, 12, 8, tzinfo=dt.timezone.utc)
    rec = lambda d, m: gs.record_from_gate({"decision": d, "reasons": []}, t, mode=m)
    s = gs.summarize([rec("fail", "observe"), rec("pass", "observe"), rec("fail", "enforce"), gs.record_from_gate({"decision": "pass", "reasons": []}, t)])
    assert s["by_mode"] == {"enforce": 2, "observe": 2}
    assert s["observed_would_block"] == 1       # observe 기간에 enforce 였다면 막혔을 건수
    # #348: 실제 차단은 enforce 결정만 센다. enforce 결정 2건 중 fail 1건 = 50%. 관찰 결정의 fail 은 넣지 않는다
    assert s["enforced_blocked"] == pytest.approx(0.5)
    md = gs.markdown(s)
    assert "실제 차단(enforce 결정 기준) 50%" in md and "결정 기준 fail+not_ready" in md


class _Srv:
    def __call__(self, method, path, body):
        if path.endswith("/runs"):
            return 202, {"id": f"run-{body['ref']}"}
        if path.endswith("/result"):
            return 200, {"status": "succeeded"}
        if path.endswith("/comparisons"):
            return 201, {"id": "c1", "result": {"comparison": {"comparability": {"comparable": True}, "advisory": [], "delta": []}}}
        return 201, {"id": "d1", "decision": "fail", "exit_code": 0, "mode": "observe", "approved": True,
                     "reasons": [{"rule": "metric.correctness", "severity": "fail", "message": "x", "enforced": True}]}


def test_ci_gate_comment_says_observe_and_exit_code_follows_the_server():
    res = cg.evaluate(_Srv(), "p", "d", "pol", L("base.json"), L("head.json"))
    assert res["mode"] == "observe" and res["decision"] == "fail" and res["exit_code"] == 0
    md = cg.markdown(res, "https://arg.example", "p", "a" * 40, "b" * 40)
    assert "FAIL" in md and "관찰 모드" in md


def test_stats_markdown_mentions_observed_decisions():
    import datetime as dt
    t = dt.datetime(2026, 12, 8, tzinfo=dt.timezone.utc)
    s = gs.summarize([gs.record_from_gate({"decision": "fail", "reasons": []}, t, mode="observe")])
    assert "관찰 모드 결정 1건" in gs.markdown(s) and "막혔을 결정 1건" in gs.markdown(s)
