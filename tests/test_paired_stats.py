"""#189 paired non-inferiority: known answers, A/A false-alarm rate, planted regression, repeats==1 path, unknown sigma."""
import copy
import json
import math
import pathlib
import random

import pytest

from arg import compare as cp, paired_stats as ps, policy as pol

FX = pathlib.Path(__file__).parent / "fixtures"


def test_mcnemar_exact_known_values():
    assert ps.mcnemar_exact(0, 0) == 1.0
    assert ps.mcnemar_exact(5, 5) == 1.0
    assert ps.mcnemar_exact(0, 10) == pytest.approx(2 * 0.5**10)
    assert ps.mcnemar_exact(2, 8) == pytest.approx(2 * (1 + 10 + 45) / 1024)


def test_exact_lower_proportion_known_values():
    # all successes: lower bound solves p**n = alpha
    assert ps.exact_lower_proportion(10, 10) == pytest.approx(0.05 ** (1 / 10), abs=1e-6)
    assert ps.exact_lower_proportion(0, 10) == 0.0
    assert ps.exact_lower_proportion(5, 10) == pytest.approx(0.2224, abs=1e-3)   # one-sided 95% Clopper-Pearson


def test_bootstrap_is_deterministic_and_bounded():
    diffs = [0.0] * 20 + [-1.0] * 4
    a = ps.bootstrap_lower_bound(diffs, seed=3)
    assert a == ps.bootstrap_lower_bound(diffs, seed=3)
    assert -1.0 <= a < sum(diffs) / len(diffs)
    assert ps.bootstrap_lower_bound([0.1] * 10) == pytest.approx(0.1)   # no spread, no uncertainty


def test_identical_runs_pass_even_with_zero_delta():
    r = ps.noninferiority([1, 0, 1, 1], [1, 0, 1, 1], 0.0, 3)
    assert r["passed"] is True and r["change_pp"] == 0.0


def test_repeats_one_uses_mcnemar_and_flags_clear_drop():
    base, head = [1.0] * 40, [1.0] * 25 + [0.0] * 15
    r = ps.noninferiority(base, head, 3.0, 1)
    assert r["method"] == "mcnemar_exact" and r["n_worse"] == 15 and r["n_better"] == 0
    assert r["mcnemar_p"] == pytest.approx(2 * 0.5**15)
    assert r["passed"] is False and r["lower_pp"] < -3.0


def test_repeats_gt_one_uses_cluster_bootstrap():
    r = ps.noninferiority([1.0, 2 / 3, 1.0, 1.0], [1.0, 1 / 3, 1.0, 1.0], 3.0, 3)
    assert r["method"] == "paired_cluster_bootstrap"


def test_small_n_cannot_prove_tight_margin():
    # 24 identical-ish cases with one noisy flip: the interval is wider than a 3%p margin
    base = [1.0] * 24
    head = [1.0] * 23 + [0.0]
    assert ps.noninferiority(base, head, 3.0, 1)["passed"] is False


def _aa_pair(rnd, n=60, p=0.85, r=3):
    """Same system twice: each case has a fixed per-case success probability, repeats drawn independently."""
    q = [min(1.0, max(0.0, rnd.gauss(p, 0.15))) for _ in range(n)]
    draw = lambda: [sum(rnd.random() < x for _ in range(r)) / r for x in q]
    return draw(), draw()


def test_aa_false_alarm_rate_is_low():
    rnd, alarms, trials = random.Random(5), 0, 60
    for _ in range(trials):
        b, h = _aa_pair(rnd, n=200)      # enough cases that the margin is provable
        alarms += not ps.noninferiority(b, h, 8.0, 3, resamples=400, seed=1)["passed"]
    assert alarms / trials <= 0.15


def test_planted_regression_is_detected():
    rnd = random.Random(9)
    hits = 0
    for _ in range(30):
        b, h = _aa_pair(rnd, n=100)
        h = [x * 0.7 for x in h]                       # about -25%p
        hits += not ps.noninferiority(b, h, 5.0, 3, resamples=400, seed=1)["passed"]
    assert hits == 30


def _policy(method):
    return pol.load({"version": 1, "name": "t", "noise_method": method, "approval": {"thresholds_approved": True},
                     "rules": [{"metric": "correctness", "max_drop_pp": 3.0}]})


def _cmp(base, head):
    L = lambda n: json.loads((FX / n).read_text(encoding="utf-8"))
    return cp.compare(L(base), L(head))


def test_default_policy_keeps_within_noise_and_reports_it():
    out = pol.decide(_cmp("base.json", "head.json"), pol.load({"version": 1, "approval": {}, "rules": [{"metric": "correctness", "max_drop_pp": 3.0}]}))
    assert out["policy"]["noise_method"] == "within_noise" and "noninferiority" not in out


def test_paired_policy_reports_method_in_decision():
    res = _cmp("base.json", "head.json")
    out = pol.decide(res, _policy("paired_noninferiority"))
    if "noninferiority" in out:                         # fixtures may lack per-case data; then it falls back
        assert out["noninferiority"]["correctness"]["noise_method"] == "paired_noninferiority"
    assert out["policy"]["noise_method"] == "paired_noninferiority"
    assert "paired_noninferiority" in pol.markdown(out)


def _synthetic(drop_cases, n=40, repeats=1):
    row = lambda cid, b, h: {"case_id": cid, "category": "x", "base_correct_rate": b, "head_correct_rate": h}
    diff = [row(f"c{i}", 1.0, 0.0 if i < drop_cases else 1.0) for i in range(n)]
    chg = -100.0 * drop_cases / n
    return {"head": {"repeats": repeats, "dataset": {"digest": "d"}}, "comparison": {"comparability": {"comparable": True}, "delta": [
        {"name": "correctness", "base": 1.0, "head": 1 + chg / 100, "change": chg, "within_noise": False}]}, "cases_diff": diff}


def test_decide_paired_flags_planted_drop_and_passes_no_change():
    p = _policy("paired_noninferiority")
    bad = pol.decide(_synthetic(10), p)
    assert any(r["rule"] == "metric.correctness" and r["severity"] == "fail" and "비열등성" in r["message"] for r in bad["reasons"])
    assert bad["noninferiority"]["correctness"]["method"] == "mcnemar_exact"     # repeats == 1
    ok = pol.decide(_synthetic(0), p)
    assert not any(r["rule"] == "metric.correctness" for r in ok["reasons"])


def test_unknown_sigma_is_reported_not_skipped():
    row = cp.delta_row("cost", {"mean": 1.0, "stddev": None}, {"mean": 2.0, "stddev": None}, 24)
    assert row["noise_status"] == "unknown" and row["within_noise"] is None
    q = cp.delta_row("correctness", {"mean": 0.9, "stddev": None}, {"mean": 0.8, "stddev": None}, 24)
    assert q["noise_status"] == "unknown"
    res = {"head": {"dataset": {"digest": "d"}}, "comparison": {"comparability": {"comparable": True}, "delta": [row]}}
    p = pol.load({"version": 1, "approval": {"thresholds_approved": True}, "rules": [{"metric": "cost", "max_increase_pct": 50}]})
    msgs = [r["message"] for r in pol.decide(res, p)["reasons"] if r["rule"] == "metric.cost"]
    assert msgs and "편차 미상" in msgs[0]


@pytest.mark.parametrize("bad", [{"noise_method": "bogus"}, {"noninferiority": {"seed": "x"}}, {"noninferiority": {"zzz": 1}},
                                 {"noninferiority": {"resamples": 5}}])
def test_invalid_noise_config_rejected(bad):
    with pytest.raises(pol.PolicyError):
        pol.load({"version": 1, "approval": {}, "rules": [{"metric": "correctness", "max_drop_pp": 3.0}], **bad})
