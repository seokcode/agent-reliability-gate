from arg import router as r


def test_labeled_uses_rule_and_never_escalates_unless_high_risk():
    assert r.decide(True, "oom_killed") == r.Route("rule", False, "")
    assert r.decide(True, "permission_denied").escalate_to_human is True


def test_open_ended_uses_llm_judge():
    assert r.decide(False, "oom_killed", judge_score=1.0) == r.Route("llm_judge", False, "")
    assert r.decide(False, "oom_killed", judge_score=0.0).escalate_to_human is False


def test_ambiguous_band_boundaries_inclusive():
    assert r.decide(False, "oom_killed", judge_score=0.3).escalate_to_human is True
    assert r.decide(False, "oom_killed", judge_score=0.7).escalate_to_human is True
    assert r.decide(False, "oom_killed", judge_score=0.29).escalate_to_human is False
    assert r.decide(False, "oom_killed", judge_score=0.71).escalate_to_human is False


def test_judge_failure_goes_to_human():
    assert r.decide(False, "oom_killed", judge_failed=True).reason == "judge output unusable"
    assert r.decide(False, "oom_killed", judge_score=None).escalate_to_human is True


def test_high_risk_wins_even_with_confident_pass():
    x = r.decide(False, "missing_secret_or_config", judge_score=1.0)
    assert x.escalate_to_human is True and x.reason == "high-risk category"


def test_human_priority_orders_signals_by_weight():
    from arg.router import human_priority
    base = dict(repeat_inconsistent=False, high_risk_prediction=False, quote_not_in_log=False, generic_evidence_only=False, predicted_other=False)
    assert human_priority(**{**base, "repeat_inconsistent": True}) > human_priority(**{**base, "high_risk_prediction": True}) > 0
    assert human_priority(**{**base, "predicted_other": True}) < 0   # other 예측은 오답률이 낮아 우선순위를 낮춘다
