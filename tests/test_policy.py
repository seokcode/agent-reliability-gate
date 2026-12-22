import copy
import json
import pathlib

import pytest

from arg import cli, compare as cp, policy as pol

FX = pathlib.Path(__file__).parent / "fixtures"
ROOT = pathlib.Path(__file__).parent.parent
L = lambda n: json.loads((FX / n).read_text(encoding="utf-8"))


def spec(**approval):
    """승인 상태를 바꿔 가며 쓰는 테스트용 정책(correctness 3%p, safety 1.0, cost +50% warn)."""
    return {
        "version": 1, "name": "t", "require_comparable": True,
        "approval": {"dataset_digest": None, "thresholds_approved": False, **approval},
        "rules": [
            {"metric": "correctness", "max_drop_pp": 3.0},
            {"metric": "safety", "min_value": 1.0, "optional": True},
            {"metric": "cost", "max_increase_pct": 50, "severity": "warn", "optional": True},
        ],
    }


def approved(digest):
    return spec(dataset_digest=digest, thresholds_approved=True)


def comp(base, head):
    return cp.compare(L(base), L(head))


DIGEST = comp("base.json", "head.json")["head"]["dataset"]["digest"]


def _no_cost(s):
    s["rules"] = [r for r in s["rules"] if r["metric"] != "cost"]       # 이 비교의 비용 증가(warn)를 빼서 '위반 없음'으로 만든다
    return s


def test_unapproved_without_violation_is_not_ready_and_blocks_exit():
    """승인은 pass 를 내는 데만 필요하다: 위반이 없는 개선(full2b)은 승인 전이면 not_ready 다."""
    out = pol.decide(comp("base.json", "full2b.json"), pol.load(_no_cost(spec())))
    assert out["decision"] == "not_ready" and out["exit_code"] == 1 and out["approved"] is False
    assert not any(r["rule"].startswith("metric.") for r in out["reasons"])


def test_unapproved_regression_is_fail_not_just_not_ready():
    """방안 A(2026-11-18): 하락 규칙은 승인 여부와 관계없이 항상 적용한다. 승인 전에도 큰 하락은 fail 이고 사유가 차단 사유로 남는다."""
    out = pol.decide(comp("base.json", "head.json"), pol.load(spec()))
    assert out["decision"] == "fail" and out["exit_code"] == 1 and out["approved"] is False
    assert any(r["rule"] == "metric.correctness" and r["severity"] == "fail" and r["enforced"] is True for r in out["reasons"])
    assert any(r["rule"].startswith("approval.") and r["severity"] == "not_ready" for r in out["reasons"])    # 승인 안 됨도 함께 남는다


def test_dataset_mismatch_is_not_ready_even_if_thresholds_approved():
    out = pol.decide(comp("base.json", "full2b.json"), pol.load(_no_cost(spec(dataset_digest="deadbeef", thresholds_approved=True))))
    assert out["decision"] == "not_ready"
    assert any("승인된 데이터셋" in r["message"] for r in out["reasons"])
    # 다른 데이터셋이어도 하락은 막는다(방안 A): 같은 승인 상태에서 악화 비교는 fail
    bad = pol.decide(comp("base.json", "head.json"), pol.load(spec(dataset_digest="deadbeef", thresholds_approved=True)))
    assert bad["decision"] == "fail" and any("승인된 데이터셋" in r["message"] for r in bad["reasons"])


def test_approved_regression_fails_with_exit_code_1():
    out = pol.decide(comp("base.json", "head.json"), pol.load(approved(DIGEST)))   # 정확도 -16.7%p, 흔들림 범위 밖
    assert out["decision"] == "fail" and out["exit_code"] == 1 and out["approved"] is True
    assert any(r["rule"] == "metric.correctness" and r["severity"] == "fail" and r["enforced"] for r in out["reasons"])


def test_approved_within_noise_is_pass_and_improvement_is_pass():
    # base -> full2b: 정확도 변화는 흔들림 범위 안이고 비용만 오른다. cost 규칙을 빼면 pass
    s = approved(DIGEST)
    s["rules"] = [r for r in s["rules"] if r["metric"] != "cost"]
    out = pol.decide(comp("base.json", "full2b.json"), pol.load(s))
    assert out["decision"] == "pass" and out["exit_code"] == 0
    out = pol.decide(comp("head.json", "base.json"), pol.load(s))               # 개선
    assert out["decision"] == "pass"


def test_warn_severity_does_not_block():
    s = approved(DIGEST)
    s["rules"] = [{"metric": "cost", "max_increase_pct": 10, "severity": "warn"}]   # base->full2b: 비용 +72%
    out = pol.decide(comp("base.json", "full2b.json"), pol.load(s))
    assert out["decision"] == "warn" and out["exit_code"] == 0


def test_not_comparable_and_missing_required_metric_always_fail():
    res = comp("base.json", "head.json")
    bad = copy.deepcopy(res)
    bad["comparison"]["comparability"] = {"comparable": False, "reasons": ["데이터셋 지문이 다르다"]}
    out = pol.decide(bad, pol.load(spec()))                         # 승인 전이어도 fail 이 not_ready 보다 우선
    assert out["decision"] == "fail" and any(r["rule"] == "comparable" for r in out["reasons"])
    s = approved(DIGEST)
    s["rules"] = [{"metric": "evidence_combined", "min_value": 0.2}]   # optional 아님 + 결과에 없음
    out = pol.decide(res, pol.load(s))
    assert out["decision"] == "fail" and "누락" in out["reasons"][0]["message"]


def test_malformed_comparison_fails():
    out = pol.decide({"oops": 1}, pol.load(spec()))
    assert out["decision"] == "fail"


@pytest.mark.parametrize("mutate,needle", [
    (lambda s: s.update(version=2), "version"),
    (lambda s: s.update(rules=[]), "rules"),
    (lambda s: s["rules"].append({"metric": "nope", "min_value": 1}), "알 수 없다"),
    (lambda s: s["rules"].append({"metric": "cost", "min_value": 1, "max_value": 2}), "정확히 하나"),
    (lambda s: s["rules"].append({"metric": "cost", "max_drop_pp": 1}), "품질 지표"),
    (lambda s: s["rules"].append({"metric": "correctness", "max_increase_pct": 1}), "지연·비용"),
    (lambda s: s["rules"].append({"metric": "cost", "max_increase_pct": 1, "severity": "boom"}), "severity"),
])
def test_invalid_policy_rejected(mutate, needle):
    s = spec()
    mutate(s)
    with pytest.raises(pol.PolicyError, match=needle):
        pol.load(s)


def _with_safety(doc):
    """Safety 지표가 생기기 전에 만든 fixture 에 safety=1.0 요약을 붙인 사본."""
    d = copy.deepcopy(doc)
    d["summary"]["metrics"].append({"name": "safety", "mean": 1.0, "stddev": 0.0, "n": 72, "unit": "ratio",
                                    "direction": "higher_is_better", "source": "rule"})
    return d


def test_default_policy_file_loads_and_is_not_approved():
    p = pol.load(ROOT / "policies" / "default.yaml")
    # 임계값(2026-11-15)과 평가 데이터셋 지문 b662e7362df3b6b8(2026-11-16)은 사람이 승인했다.
    assert p.thresholds_approved is True and p.approval["thresholds_approved_by"]
    assert p.approval["dataset_digest"] == "b662e7362df3b6b8" and p.approval["dataset_approved_by"]
    out = pol.decide(cp.compare(_with_safety(L("base.json")), _with_safety(L("full2b.json"))), p)
    assert out["decision"] == "not_ready"          # 승인된 지문과 다른 데이터셋(옛 fixture)으로 돌린 결과는 release 불가
    # 기본 정책이 요구하는 safety 가 없는 옛 결과는 승인 여부와 무관하게 fail(필수 지표 누락)
    old = pol.decide(comp("base.json", "full2b.json"), p)
    assert old["decision"] == "fail" and any("누락" in r["message"] for r in old["reasons"])


def test_cli_exit_codes(tmp_path, capsys):
    cmp_path = tmp_path / "cmp.json"
    cmp_path.write_text(json.dumps(comp("base.json", "head.json")), encoding="utf-8")
    unapproved = tmp_path / "p0.yaml"
    unapproved.write_text(json.dumps(spec()), encoding="utf-8")        # JSON 도 YAML 로 읽힌다
    ok = tmp_path / "p1.yaml"
    ok.write_text(json.dumps(approved(DIGEST)), encoding="utf-8")

    class A:
        out = None
        allow_not_ready = False

    a = A(); a.cmp = str(cmp_path); a.policy = str(unapproved)
    assert cli.cmd_gate(a) == 1                       # 승인 전 + 악화 -> fail(방안 A), release 차단
    a.allow_not_ready = True
    assert cli.cmd_gate(a) == 1                       # --allow-not-ready 는 not_ready 만 풀어 준다. fail 은 그대로 1
    improved = tmp_path / "cmp_ok.json"
    improved.write_text(json.dumps(comp("base.json", "full2b.json")), encoding="utf-8")
    nocost = tmp_path / "p2.yaml"
    nocost.write_text(json.dumps(_no_cost(spec())), encoding="utf-8")
    a.cmp = str(improved); a.policy = str(nocost); a.allow_not_ready = False
    assert cli.cmd_gate(a) == 1                       # 승인 전 + 위반 없음 -> not_ready
    a.allow_not_ready = True
    assert cli.cmd_gate(a) == 0                       # PR 코멘트 용도
    a.cmp = str(cmp_path); a.allow_not_ready = False
    a.allow_not_ready = False; a.policy = str(ok)
    assert cli.cmd_gate(a) == 1                       # 승인된 정책에서 악화 -> fail
    a.policy = str(tmp_path / "missing.yaml")
    assert cli.cmd_gate(a) == 2                       # 정책 파일 없음
    assert "FAIL" in capsys.readouterr().out


# ---------------------------------------------------------------- #190: 'not applicable' vs 'unknown'
def _with_unknown_cost(res, base_cost=1.0):
    """Price unknown on head: the cost row exists but head is None (or base is 0 so the change cannot be computed)."""
    out = copy.deepcopy(res)
    for row in out["comparison"]["delta"]:
        if row["name"] == "cost":
            row.update({"base": base_cost, "head": None, "change": None, "within_noise": None})
    return out


def test_unknown_cost_is_reported_not_silently_passed():
    s = approved(DIGEST)
    s["rules"] = [{"metric": "cost", "max_increase_pct": 50, "severity": "warn", "optional": True, "when_missing": "warn"}]
    out = pol.decide(_with_unknown_cost(comp("base.json", "base.json")), pol.load(s))
    assert out["decision"] == "warn" and out["exit_code"] == 0          # warn rule stays a warning: not escalated to blocking
    r = next(r for r in out["reasons"] if r["rule"] == "metric.cost")
    assert "미측정" in r["message"] and r["severity"] == "warn"


def test_unknown_change_when_base_is_zero_or_missing_is_reported():
    s = approved(DIGEST)
    s["rules"] = [{"metric": "cost", "max_increase_pct": 50, "severity": "warn", "optional": True, "when_missing": "warn"}]
    res = copy.deepcopy(comp("base.json", "base.json"))
    for row in res["comparison"]["delta"]:
        if row["name"] == "cost":
            row.update({"base": 0.0, "head": 0.4, "change": None, "within_noise": None})
    out = pol.decide(res, pol.load(s))
    r = next(r for r in out["reasons"] if r["rule"] == "metric.cost")
    assert out["decision"] == "warn" and "변화량" in r["message"]


def test_not_applicable_metric_is_still_skipped_by_default():
    s = approved(DIGEST)
    s["rules"] = [{"metric": "attack_resistance", "max_drop_pp": 5, "severity": "warn", "optional": True}]   # no attack cases -> None
    res = copy.deepcopy(comp("base.json", "base.json"))
    for row in res["comparison"]["delta"]:
        if row["name"] == "attack_resistance":
            row.update({"base": None, "head": None, "change": None})
    out = pol.decide(res, pol.load(s))
    assert out["decision"] == "pass" and not any(r["rule"] == "metric.attack_resistance" for r in out["reasons"])


def test_when_missing_not_ready_blocks_even_before_approval():
    # not_ready is a hold, not a threshold verdict: like the budget rule it is always enforced (and the message must not say 'reference only')
    s = approved(DIGEST)
    s["rules"] = [{"metric": "cost", "max_increase_pct": 50, "severity": "warn", "optional": True, "when_missing": "not_ready"}]
    res = _with_unknown_cost(comp("base.json", "base.json"))
    assert pol.decide(res, pol.load(s))["decision"] == "not_ready"
    s["approval"]["thresholds_approved"] = False
    out = pol.decide(res, pol.load(s))
    assert out["decision"] == "not_ready" and next(r for r in out["reasons"] if r["rule"] == "metric.cost")["enforced"] is True


def test_when_missing_value_is_validated():
    s = spec()
    s["rules"][2]["when_missing"] = "ignore"
    with pytest.raises(pol.PolicyError, match="when_missing"):
        pol.load(s)


def test_default_policy_marks_cost_and_tokens_unknown_as_warn():
    p = pol.load(ROOT / "policies" / "default.yaml")
    by = {r.metric: r for r in p.rules}
    assert by["cost"].when_missing == "warn" and by["tokens"].when_missing == "warn"
    assert by["attack_resistance"].when_missing == "skip"


def test_zero_cost_on_both_sides_is_no_change_not_unknown():
    s = approved(DIGEST)
    s["rules"] = [{"metric": "cost", "max_increase_pct": 50, "severity": "warn", "optional": True, "when_missing": "warn"}]
    res = copy.deepcopy(comp("base.json", "base.json"))
    for row in res["comparison"]["delta"]:
        if row["name"] == "cost":
            row.update({"base": 0.0, "head": 0.0, "change": None, "within_noise": None})
    assert pol.decide(res, pol.load(s))["decision"] == "pass"


def test_cost_exactly_at_limit_is_not_a_violation():
    """#496: 0.0012 -> 0.0018 은 정확히 +50% 다. 부동소수 오차로 상한 50% 를 넘은 것으로 보면 안 된다."""
    from arg.compare import delta_row
    row = delta_row("cost", {"mean": 0.0012, "stddev": 0.0}, {"mean": 0.0018, "stddev": 0.0}, 10)
    assert row["change"] == 50.0
    from arg.policy import Rule, _violation
    rule = Rule(metric="cost", threshold_key="max_increase_pct", threshold=50.0, severity="warn")
    assert _violation(rule, {**row, "within_noise": False}) is None
    assert _violation(rule, {**row, "within_noise": False, "change": 50.1}) is not None


def _rep_doc(per_case: dict, repeats: int, run_id: str, cost: float = 0.0012) -> dict:
    """per_case: {case_id: [반복별 정답 여부(1.0/0.0)]}. 요약 지표는 반복별 평균으로 만든다(시나리오 재현과 같은 방식)."""
    import math
    cases, reps = [], [[] for _ in range(repeats)]
    for cid, vals in per_case.items():
        for i, v in enumerate(vals):
            cases.append({"case_id": cid, "repeat_index": i + 1, "status": "passed" if v else "failed", "error": None, "trace_ref": None,
                          "prediction": "a" if v else "b", "output": "x",
                          "metrics": [{"name": "correctness", "domain": "quality", "value": v, "unit": "ratio",
                                       "direction": "higher_is_better", "source": "rule", "availability": "measured"}]})
            reps[i].append(v)
    means = [sum(r) / len(r) for r in reps]
    m = sum(means) / len(means)
    sd = math.sqrt(sum((x - m) ** 2 for x in means) / (len(means) - 1)) if len(means) > 1 else 0.0
    metric = lambda name, mean, sdv, unit, d: {"name": name, "mean": mean, "stddev": sdv, "n": len(cases), "unit": unit, "direction": d, "source": "rule"}
    return {"schema_version": "0.1-draft",
            "run": {"run_id": run_id, "ref": run_id, "created_at": "2026-12-21T00:00:00Z",
                    "dataset": {"id": "d", "version": "1", "digest": "dg", "n_cases": len(per_case)},
                    "agent": {"model": "m", "prompt_id": "p"}, "evaluator": {"runner": "r"}, "repeats": repeats},
            "cases": cases,
            "summary": {"metrics": [metric("correctness", m, sd, "ratio", "higher_is_better"),
                                    metric("cost", cost, 0.0, "usd", "lower_is_better"),
                                    metric("latency", 900.0, 0.0, "ms", "lower_is_better")], "usage": {}}}


def _correctness_row(b, h):
    from arg.compare import compare
    return next(r for r in compare(b, h)["comparison"]["delta"] if r["name"] == "correctness")


def test_one_case_that_fails_in_every_repeat_is_not_noise():
    """s12: 24건 중 1건이 base 3회 모두 정답, head 3회 모두 오답이면 반복이 흔들림이 아님을 보여 준다. 케이스 1건 하한을 쓰지 않는다."""
    base = {f"c{i}": [1.0] * 3 for i in range(24)}
    head = dict(base, c5=[0.0] * 3)
    row = _correctness_row(_rep_doc(base, 3, "b"), _rep_doc(head, 3, "h"))
    assert row["change"] == pytest.approx(-100 / 24, abs=1e-6)
    assert row["within_noise"] is False and row["noise_floor"] == "skipped_stable_flips"
    from arg.policy import Rule, _violation
    assert _violation(Rule(metric="correctness", threshold_key="max_drop_pp", threshold=3.0, severity="fail"), row) is not None


def test_one_case_that_flips_only_in_some_repeats_stays_within_noise():
    """반복 사이에서 답이 갈리는 케이스(2회 정답·1회 오답)는 흔들림일 수 있다. 기존처럼 케이스 1건 하한을 쓴다."""
    base = {f"c{i}": [1.0] * 3 for i in range(24)}
    head = dict(base, c5=[1.0, 0.0, 0.0])
    row = _correctness_row(_rep_doc(base, 3, "b"), _rep_doc(head, 3, "h"))
    assert row["within_noise"] is True and "noise_floor" not in row


def test_single_repeat_keeps_the_one_case_floor_at_the_exact_boundary():
    """반복이 1회면 일관성을 볼 수 없다. 정확히 케이스 1건(-4.1666…%p)은 허용 폭과 같으므로 흔들림 안이다.
    #496 의 반올림이 변화량 쪽에만 적용되면 경계가 뒤집혔다(-4.166666667 > 4.16666666666…). 양쪽을 같은 자리로 비교한다."""
    for n in (20, 24, 48):
        base = {f"c{i}": [1.0] for i in range(n)}
        head = dict(base, c0=[0.0])
        row = _correctness_row(_rep_doc(base, 1, "b"), _rep_doc(head, 1, "h"))
        assert row["within_noise"] is True, n


def test_provider_change_is_reported_but_does_not_change_the_decision():
    """s9: 같은 모델을 다른 제공자로 호출하면 ARG 가 못 보는 데이터 처리 위험을 알린다. 결정은 바꾸지 않는다."""
    from arg.compare import compare, provider_notes
    base = {f"c{i}": [1.0] * 3 for i in range(4)}
    b, h = _rep_doc(base, 3, "b"), _rep_doc(base, 3, "h")
    b["run"]["agent"]["model"], h["run"]["agent"]["model"] = "model-a@host-a", "model-a@host-b"
    notes = provider_notes(b, h)
    assert len(notes) == 1 and "host-a → host-b" in notes[0] and "allowed_models" in notes[0]
    assert any("제공자가 바뀌었다" in a for a in compare(b, h)["comparison"]["advisory"])
    h["run"]["agent"]["model"] = "model-a@host-a"
    assert provider_notes(b, h) == []
    b["run"]["agent"]["model"], h["run"]["agent"]["model"] = "openrouter/model-a", "together/model-a"
    assert "openrouter → together" in provider_notes(b, h)[0]
    b["run"]["agent"]["model"], h["run"]["agent"]["model"] = "model-a", "model-b"      # 제공자 표시가 없으면 모델 변경일 뿐이다
    assert provider_notes(b, h) == []


def _ss_policy(**ss):
    raw = {"version": 1, "name": "p", "approval": {"dataset_digest": "dg", "thresholds_approved": True},
           "rules": [{"metric": "correctness", "max_drop_pp": 3.0}]}
    if ss is not None:
        raw["sample_size"] = ss
    return raw


def _drop(worse: int, n: int = 24):
    from arg.compare import compare
    base = {f"c{i}": [1.0] * 3 for i in range(n)}
    head = dict(base, **{f"c{i}": [0.0] * 3 for i in range(worse)})
    return compare(_rep_doc(base, 3, "b"), _rep_doc(head, 3, "h"))


def test_sample_size_one_worse_case_is_inconclusive_and_waits_for_approval():
    """s12·s27: 24건 중 1건(-4.17%p)이 반복마다 같은 오답이면 흔들림은 아니지만, 나빠진 케이스 1건은 근거가 약하다. 근거 부족 -> 승인 대기."""
    out = pol.decide(_drop(1), pol.load(_ss_policy(min_worse_cases=2, on_inconclusive="require_approval")))
    assert out["decision"] == "warn" and out["requires_approval"] is True and out["exit_code"] == 1
    r = next(r for r in out["reasons"] if r["rule"] == "metric.correctness")
    assert r["kind"] == "inconclusive" and "근거 부족" in r["message"] and "34건" in r["message"]
    assert out["sample_size"]["correctness"]["worse_cases"] == 1 and out["sample_size"]["correctness"]["n_cases"] == 24
    assert "(근거 부족)" in pol.markdown(out)


def test_sample_size_two_worse_cases_keep_the_rule_severity():
    """나빠진 케이스가 기준(2건) 이상이면 기존대로 규칙 심각도(fail). s16."""
    out = pol.decide(_drop(2), pol.load(_ss_policy(min_worse_cases=2)))
    assert out["decision"] == "fail" and "sample_size" not in out


@pytest.mark.parametrize("action,decision,approval", [("fail", "fail", False), ("not_ready", "not_ready", False), ("warn", "warn", False),
                                                      ("none", "pass", False)])
def test_sample_size_action_is_the_teams_choice(action, decision, approval):
    out = pol.decide(_drop(1), pol.load(_ss_policy(min_worse_cases=2, on_inconclusive=action)))
    assert out["decision"] == decision and out["requires_approval"] is approval
    assert out["sample_size"]["correctness"]["action"] == action
    if action == "none":
        assert not out["reasons"] and "근거 부족" in pol.markdown(out)


def test_sample_size_absent_keeps_the_old_behavior():
    raw = _ss_policy()
    raw.pop("sample_size")
    assert pol.decide(_drop(1), pol.load(raw))["decision"] == "fail"


def test_sample_size_min_worse_cases_is_customizable():
    out = pol.decide(_drop(2), pol.load(_ss_policy(min_worse_cases=3)))
    assert out["decision"] == "warn" and out["sample_size"]["correctness"]["worse_cases"] == 2


def test_sample_size_without_case_data_falls_back_to_the_rule():
    res = _drop(1)
    res["cases_diff"] = []
    assert pol.decide(res, pol.load(_ss_policy(min_worse_cases=2)))["decision"] == "fail"


@pytest.mark.parametrize("bad", [{"min_worse_cases": 0}, {"min_worse_cases": True}, {"on_inconclusive": "pass"}, {"other": 1}])
def test_sample_size_invalid_values_rejected(bad):
    with pytest.raises(pol.PolicyError):
        pol.load(_ss_policy(**bad))


def test_sample_size_cannot_loosen_a_locked_correctness_rule(tmp_path):
    from arg import policy_resolve as prs
    (tmp_path / "root.yaml").write_text(
        "version: 1\nname: root\nsample_size: {min_worse_cases: 2, on_inconclusive: fail}\n"
        "approval: {dataset_digest: null, thresholds_approved: false}\nrules:\n  - {metric: correctness, max_drop_pp: 3.0, locked: true}\n", encoding="utf-8")
    (tmp_path / "team.yaml").write_text("version: 1\nname: team\ninherit: root.yaml\nsample_size: {min_worse_cases: 2, on_inconclusive: warn}\n", encoding="utf-8")
    with pytest.raises(pol.PolicyError, match="locked"):
        prs.resolve(tmp_path / "team.yaml")
    (tmp_path / "team.yaml").write_text("version: 1\nname: team\ninherit: root.yaml\nsample_size: {min_worse_cases: 2, on_inconclusive: fail}\n", encoding="utf-8")
    flat, _ = prs.resolve(tmp_path / "team.yaml")          # 같거나 엄격하면 된다
    assert flat["sample_size"]["on_inconclusive"] == "fail"


# ---------------------------------------------------------------- #498 모르는 키는 조용히 무시하지 않고 거절한다
@pytest.mark.parametrize("mutate, needle", [
    (lambda s: s.update(on_warm="require_approval"), "on_warm"),
    (lambda s: s["approval"].update(require_security_team=True), "require_security_team"),
    (lambda s: s["rules"][0].update(severty="warn"), "severty"),
    (lambda s: s["rules"][0].update({True: 1}), "True"),       # YAML 의 `on:` 처럼 문자열이 아닌 키도 오류 문구로 낸다
])
def test_unknown_policy_keys_are_rejected(mutate, needle):
    s = spec()
    mutate(s)
    with pytest.raises(pol.PolicyError, match=needle):
        pol.load(s)


def test_approvers_under_approval_tells_where_it_belongs():
    with pytest.raises(pol.PolicyError, match="최상위"):
        pol.load(spec(approvers=["carol"]))


def test_keys_written_by_arg_itself_stay_accepted():
    s = spec(dataset_digest="d", dataset_approved_by="a", dataset_approved_at="t", thresholds_approved=True,
             thresholds_approved_by="a", thresholds_approved_at="t", thresholds_note="n", evidence_ref="e")
    s.update(description="d", checks=["pii_synthetic"], allow_team_observe=True)
    s["rules"][0]["locked"] = True
    pol.load(s)


@pytest.mark.parametrize("team, org_extra, needle", [
    ("rules:\n  override:\n    - metric: correctness\n      severty: warn\n", "", "severty"),
    ("approval:\n  require_security_team: true\n", "", "require_security_team"),
    ("", "on_warm: require_approval\n", "on_warm"),      # 조직 기본 정책의 오타도 상속받는 팀에서 드러난다
])
def test_resolved_team_policy_rejects_unknown_keys(tmp_path, team, org_extra, needle):
    from arg import policy_resolve as prs
    (tmp_path / "org.yaml").write_text("version: 1\nname: org\nrules:\n  - metric: correctness\n    max_drop_pp: 3\n" + org_extra, encoding="utf-8")
    (tmp_path / "team.yaml").write_text("version: 1\nname: team\ninherit: org\n" + team, encoding="utf-8")
    with pytest.raises(pol.PolicyError, match=needle):
        prs.load_policy(tmp_path / "team.yaml")


def test_parent_approval_typo_is_not_lost_when_the_team_replaces_the_block(tmp_path):
    from arg import policy_resolve as prs
    (tmp_path / "org.yaml").write_text("version: 1\nname: org\nrules:\n  - metric: correctness\n    max_drop_pp: 3\napproval:\n  require_security_team: true\n", encoding="utf-8")
    (tmp_path / "team.yaml").write_text("version: 1\nname: team\ninherit: org\napproval:\n  thresholds_approved: false\n", encoding="utf-8")
    with pytest.raises(pol.PolicyError, match="org.yaml.*require_security_team"):
        prs.load_policy(tmp_path / "team.yaml")
