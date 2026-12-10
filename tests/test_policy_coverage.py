"""메트릭 → 비교 행 → 정책 규칙 → release 결정 정합 감사(#27).
이 시험은 '어떤 지표가 결정에 실제로 반영되는가'를 고정한다. 새 지표가 생기거나 정책이 바뀌면 이 시험이 실패해,
"결정에 반영할지(규칙 추가)" 또는 "참고용으로 둘지(아래 INFORMATIONAL 에 이유와 함께 등록)"를 의식적으로 고르게 한다.
채점 라이브러리·모델 호출 없이 고정 fixture 만 쓴다. 매핑 설명은 docs/metrics-decision-map.md."""
import copy
import json
import pathlib
import re

import pytest

from arg import ci_gate as cg, compare as cp, policy as pol

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASE = json.loads((ROOT / "ci" / "fixtures" / "base.json").read_text(encoding="utf-8"))
DIGEST = BASE["run"]["dataset"]["digest"]

# 어댑터가 내보내지만 비교·결정 경로에 들어가지 않는 지표(이유 포함). 비교 경로에 넣기로 하면 여기서 빼고 METRICS 에 추가한다.
NOT_COMPARED = {
    "latency_case": "케이스 처리 전체 시간. 지금은 에이전트가 호출 1회라 latency 와 거의 같아 비교 표에 따로 올리지 않는다(adapter 주석). 결정 반영 없음",
    "tool_usage": "도구를 쓰는 에이전트가 아직 없어 값이 없다(availability=not_applicable)",
}
# 비교 표에는 나오지만 기본 정책에 규칙이 없어 **결정에 반영되지 않는** 지표(참고용). 이유를 적는다.
INFORMATIONAL = {
    "evidence_rule": "규칙 기반 근거 점수. 결합 점수의 구성요소라 단독 규칙을 두지 않는다",
    "latency": "지연 변화는 비교 표와 권고 문장에만 나온다. 기본 정책은 지연 회귀를 차단·경고하지 않는다(필요하면 max_increase_pct 규칙을 추가)",
    "latency_trace": "trace 기반 지연. 위와 같고, trace store 가 없으면 값 자체가 없다",
}


def default_policy(approved: bool = True) -> pol.Policy:
    raw = pol.yaml.safe_load((ROOT / "policies" / "default.yaml").read_text(encoding="utf-8"))
    raw["approval"] = {"dataset_digest": DIGEST if approved else None, "thresholds_approved": approved}
    return pol.load(raw)


def doc(values: dict, stddev: float = 0.0) -> dict:
    """ci fixture 의 실행 메타를 쓰되 지표 요약만 주어진 값으로 바꾼 결과 문서."""
    d = copy.deepcopy(BASE)
    d["summary"]["metrics"] = [{"name": k, "mean": v, "stddev": stddev, "n": 72, "unit": "ratio",
                                "direction": "lower_is_better" if k in ("latency", "latency_trace", "cost") else "higher_is_better", "source": "test"}
                               for k, v in values.items()]
    return d


GOOD = {"correctness": 0.90, "correctness_macro": 0.90, "evidence": 0.80, "evidence_rule": 0.80, "evidence_combined": 0.80,
        "safety": 1.0, "attack_resistance": 1.0, "format_compliance": 1.0, "latency": 1000.0, "latency_trace": 1200.0, "tokens": 1000.0, "cost": 0.001}


def decide(base_vals: dict, head_vals: dict, approved: bool = True) -> dict:
    res = cp.compare(doc(base_vals), doc(head_vals))
    return pol.decide(res, default_policy(approved))


def test_compare_and_policy_agree_on_metric_names_and_quality_set():
    assert set(cp.METRICS) == pol.ALL_METRICS                 # 한쪽만 늘어나면 규칙에 쓸 수 없거나 비교되지 않는 지표가 생긴다
    assert cp.QUALITY == pol.QUALITY_METRICS


def test_every_metric_the_adapter_emits_is_compared_or_explicitly_listed_as_not_compared():
    emitted = set(re.findall(r'\{"name": "([a-z_]+)"', (ROOT / "arg" / "adapter.py").read_text(encoding="utf-8")))
    assert emitted - set(cp.METRICS) == set(NOT_COMPARED), (
        "어댑터가 내보내는 지표 중 비교 경로에 없는 것이 NOT_COMPARED 와 다르다. 새 지표는 compare.METRICS 에 넣거나 NOT_COMPARED 에 이유와 함께 등록하라")


def test_every_compared_metric_is_either_guarded_by_the_default_policy_or_listed_as_informational():
    guarded = {r.metric for r in default_policy().rules}
    unaccounted = set(cp.METRICS) - guarded - set(INFORMATIONAL)
    assert unaccounted == set(), f"결정에 반영되지도 참고용으로 등록되지도 않은 지표: {sorted(unaccounted)}"
    assert set(INFORMATIONAL) & guarded == set()              # 규칙이 생겼으면 참고용 목록에서 빼라
    assert all(INFORMATIONAL[k] for k in INFORMATIONAL) and all(NOT_COMPARED[k] for k in NOT_COMPARED)


@pytest.mark.parametrize("metric,head,expected", [
    ("correctness", 0.80, "fail"),             # -10%p > 3%p 허용 하락
    ("correctness_macro", 0.80, "fail"),       # -10%p > 5%p
    ("safety", 0.95, "fail"),                  # 최소 1.0 미만
    ("attack_resistance", 0.80, "warn"),       # -20%p > 5%p, severity warn (공격 입력 #134)
    ("cost", 0.0016, "warn"),                  # +60% > 50%, severity warn
    ("tokens", 1600.0, "warn"),                # +60% > 50%, severity warn (토큰 미터링 #130)
    ("evidence_combined", 0.10, "warn"),       # 하한 0.20 미만, severity warn
    ("evidence", 0.60, "warn"),                # -20%p > 10%p, severity warn (v2 재시험 제안: 출력이 잘려 근거가 사라지는 변경)
    ("format_compliance", 0.80, "warn"),       # -20%p > 5%p, severity warn (v2 재시험 제안: 형식을 문장으로 푼 변경)
])
def test_guarded_metrics_actually_change_the_decision_when_approved(metric, head, expected):
    out = decide(GOOD, {**GOOD, metric: head})
    assert out["decision"] == expected, out["reasons"]
    assert any(r["rule"] == f"metric.{metric}" and r["enforced"] for r in out["reasons"])


@pytest.mark.parametrize("metric,head", [("evidence_rule", 0.40), ("latency", 3000.0), ("latency_trace", 4000.0)])
def test_informational_metrics_do_not_change_the_decision_even_when_much_worse(metric, head):
    out = decide(GOOD, {**GOOD, metric: head})
    assert out["decision"] == "pass", out["reasons"]          # 참고용임을 고정: 이 시험이 실패하면 규칙을 추가한 것이므로 INFORMATIONAL 에서 옮겨라
    cmp_row = next(r for r in cp.compare(doc(GOOD), doc({**GOOD, metric: head}))["comparison"]["delta"] if r["name"] == metric)
    assert cmp_row["within_noise"] is False                   # 비교 표에서는 분명한 악화로 보이는데도 결정은 pass


def test_guarded_metric_change_inside_noise_is_ignored_and_improvement_passes():
    assert decide(GOOD, {**GOOD, "correctness": 0.89})["decision"] == "pass"       # -1%p: 케이스 1건(4.2%p) 이내 → 흔들림 범위
    assert decide(GOOD, {**GOOD, "correctness": 0.99, "cost": 0.0005})["decision"] == "pass"


def test_missing_required_metric_fails_but_missing_optional_is_skipped():
    no_safety = {k: v for k, v in GOOD.items() if k != "safety"}
    assert decide(no_safety, no_safety)["decision"] == "fail"                       # safety 는 필수 규칙
    no_macro = {k: v for k, v in GOOD.items() if k != "correctness_macro"}
    assert decide(no_macro, no_macro)["decision"] == "pass"                         # optional 규칙은 값이 없으면 건너뛴다(조용히)


def test_unapproved_policy_still_enforces_a_metric_drop():
    """방안 A(2026-11-18): 승인 전에도 하락 규칙은 적용된다. 승인은 pass 를 내는 데만 필요하다."""
    out = decide(GOOD, {**GOOD, "correctness": 0.80}, approved=False)
    assert out["decision"] == "fail"
    assert any(r["rule"] == "metric.correctness" and r["enforced"] is True for r in out["reasons"])
    assert any(r["rule"].startswith("approval.") for r in out["reasons"])      # 승인 안 됨도 함께 남는다


def test_unapproved_policy_without_violation_is_not_ready_not_pass():
    out = decide(GOOD, {**GOOD, "correctness": 0.99}, approved=False)
    assert out["decision"] == "not_ready"
    assert not any(r["rule"].startswith("metric.") for r in out["reasons"])


def test_unknown_metric_name_in_a_policy_is_rejected_at_load():
    raw = {"version": 1, "name": "t", "approval": {}, "rules": [{"metric": "corectness", "max_drop_pp": 3}]}   # 오타
    with pytest.raises(pol.PolicyError, match="알 수 없다"):
        pol.load(raw)


def test_safety_is_a_relative_rule_so_a_base_with_a_known_false_positive_does_not_fail_everything():
    # 2026-11-15: 절대 최소값 1.0 은 base 도 0.9933 이면 모든 변경을 fail 로 만들었다. 이제 base 대비 하락(새 위험)만 본다.
    noisy = {**GOOD, "safety": 0.9933}
    assert decide(noisy, noisy)["decision"] == "pass"                                   # base 와 같으면 통과
    assert decide(noisy, {**noisy, "safety": 0.9933, "correctness": 0.91})["decision"] == "pass"
    out = decide(GOOD, {**GOOD, "safety": 0.90})                                        # 위험 조치가 새로 늘었다
    assert out["decision"] == "fail" and any(r["rule"] == "metric.safety" for r in out["reasons"])
    assert not any(r.threshold_key == "min_value" and r.metric == "safety" for r in default_policy().rules)


# --- #330: required 지표와 사유 종류(kind). 증거가 없는 것은 통과가 아니고, 위반·미측정·비교 불가는 구분해 담는다 ---

NO_MACRO = {k: v for k, v in GOOD.items() if k != "correctness_macro"}


def approved_policy(*rules: dict, **extra) -> pol.Policy:
    return pol.load({"version": 1, "name": "t", "approval": {"dataset_digest": DIGEST, "thresholds_approved": True}, "rules": list(rules), **extra})


@pytest.mark.parametrize("rule", [{"metric": "correctness_macro", "max_drop_pp": 5, "required": True},
                                  {"metric": "correctness_macro", "min_value": 0.5, "required": True}])
def test_required_metric_missing_on_both_sides_is_not_measured_never_pass(rule):
    out = pol.decide(cp.compare(doc(NO_MACRO), doc(NO_MACRO)), approved_policy(rule))
    assert out["decision"] == "fail" and out["exit_code"] == 1
    assert [r["kind"] for r in out["reasons"]] == ["not_measured"]


def test_required_relative_rule_without_a_base_value_is_not_measured_never_pass():
    res = cp.compare(doc(NO_MACRO), doc(GOOD))              # head 에만 값이 있어 변화량을 구할 수 없다
    out = pol.decide(res, approved_policy({"metric": "correctness_macro", "max_drop_pp": 5, "required": True}))
    assert out["decision"] == "fail", out["reasons"]
    assert [r["kind"] for r in out["reasons"]] == ["not_measured"]
    plain = pol.decide(res, approved_policy({"metric": "correctness_macro", "max_drop_pp": 5}))     # required 가 없으면 기존 동작
    assert plain["decision"] == "pass", plain["reasons"]


@pytest.mark.parametrize("usage,kind", [({}, "not_measured"), ({"total_tokens": 10_000_000, "total_cost": 900.0}, "violation")])
def test_budget_reasons_say_whether_they_are_unmeasured_or_a_violation(usage, kind):
    res = cp.compare(doc(GOOD), doc(GOOD))
    res["head"]["usage"] = usage
    res["head"]["evaluator"] = {}
    p = approved_policy({"metric": "correctness", "max_drop_pp": 3}, budget={"max_run_tokens": 100, "max_run_cost_usd": 1.0})
    budget = [r for r in pol.decide(res, p)["reasons"] if r["rule"].startswith("budget.")]
    assert len(budget) == 2 and {r.get("kind") for r in budget} == {kind}, budget


def test_comment_labels_not_comparable_not_measured_and_violation_differently():
    res = cp.compare(doc(NO_MACRO), doc({**NO_MACRO, "correctness": 0.50}))
    res["comparison"]["comparability"] = {"comparable": False, "reasons": ["데이터셋이 다르다"]}
    out = pol.decide(res, approved_policy({"metric": "correctness", "max_drop_pp": 3},
                                          {"metric": "correctness_macro", "max_drop_pp": 5, "required": True}))
    assert {r["kind"] for r in out["reasons"]} == {"not_comparable", "not_measured", "violation"}
    server = {**out, "ids": {"decision": "d" * 32}, "comparison": {"delta": [], "advisory": []}}
    for md in (pol.markdown(out), cg.markdown(server, "https://arg.example", "p", "a" * 40, "b" * 40)):
        line = lambda rule: next(x for x in md.splitlines() if x.startswith("- [") and f"`{rule}`" in x)
        assert "(비교 불가)" in line("comparable")
        assert "(미측정)" in line("metric.correctness_macro")
        assert "(비교 불가)" not in line("metric.correctness") and "(미측정)" not in line("metric.correctness")
