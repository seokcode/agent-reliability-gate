"""작은 정확도 하락을 warn 으로 낮추는 정책(small_drop, arg/smalldrop.py) 시험. 모델 호출·네트워크 없음, 고정 합성 자료만.
확인할 것: (1) 확실한 하락은 fail 유지 (2) 우연일 수 있는 작은 하락은 warn (3) 소표본 라벨이 만든 라벨 평균 하락은 warn
(4) 무변화는 pass (5) 케이스별 자료가 없거나 요약과 안 맞으면 기존 규칙(fail) (6) 꺼 두면 기존 동작 (7) 정책 검증."""
import copy
import pathlib

import pytest

from arg import ci_gate as cg, compare as cp, policy as pol, smalldrop

ROOT = pathlib.Path(__file__).resolve().parents[1]
DIGEST = "d" * 12


def make_policy(**small):
    raw = pol.yaml.safe_load((ROOT / "policies" / "default.yaml").read_text(encoding="utf-8"))
    raw["approval"] = {"dataset_digest": DIGEST, "thresholds_approved": True}
    if small is not None:
        raw["small_drop"] = dict(raw["small_drop"], **small)
    return pol.load(raw)


def make_res(cases, macro=True, change=None):
    """cases: [(category, base_rate, head_rate)]. 요약 지표(correctness, correctness_macro)는 케이스에서 계산한다(change 로 덮어쓸 수 있음)."""
    n = len(cases)
    b = sum(c[1] for c in cases) / n
    h = sum(c[2] for c in cases) / n
    per = {}
    for cat, br, hr in cases:
        per.setdefault(cat, []).append((br, hr))
    mb = sum(sum(x[0] for x in v) / len(v) for v in per.values()) / len(per)
    mh = sum(sum(x[1] for x in v) / len(v) for v in per.values()) / len(per)
    chg = (h - b) * 100 if change is None else change
    rows = [{"name": "correctness", "base": b, "head": h, "change": chg, "change_kind": "pp", "within_noise": False}]
    rows.append({"name": "safety", "base": 1.0, "head": 1.0, "change": 0.0, "change_kind": "pp", "within_noise": True})   # 정책의 필수 지표
    if macro:
        rows.append({"name": "correctness_macro", "base": mb, "head": mh, "change": (mh - mb) * 100, "change_kind": "pp", "within_noise": False})
    diff = [{"case_id": f"c{i}", "category": cat, "base_correct_rate": br, "head_correct_rate": hr} for i, (cat, br, hr) in enumerate(cases)]
    return {"comparison": {"comparability": {"comparable": True, "reasons": []}, "delta": rows}, "head": {"dataset": {"digest": DIGEST}}, "cases_diff": diff}


def spread(n_flip_wrong, n_flip_right, n_total=100, cats=("a", "b", "c", "d")):
    """base 는 모두 정답, 일부만 head 에서 오답이 된다(오답 뒤집힘 n_flip_wrong). base 오답 중 head 정답이 되는 건 n_flip_right."""
    cases = []
    for i in range(n_total):
        cat = cats[i % len(cats)]
        if i < n_flip_wrong:
            cases.append((cat, 1.0, 0.0))
        elif i < n_flip_wrong + n_flip_right:
            cases.append((cat, 0.0, 1.0))
        else:
            cases.append((cat, 1.0, 1.0))
    return cases


def reasons(res, **small):
    d = pol.decide(res, make_policy(**small))
    return d["decision"], {r["rule"]: r for r in d["reasons"]}


def test_small_noisy_drop_is_warn_not_fail():
    res = make_res(spread(10, 6))            # -4%p, 신뢰구간이 0 을 포함
    dec, rs = reasons(res)
    assert dec == "warn"
    r = rs["metric.correctness"]
    assert r["severity"] == "warn" and r["enforced"] and "신뢰구간" in r["message"]


def test_confirmed_drop_stays_fail():
    res = make_res(spread(8, 0))              # -8%p, 모두 한 방향이라 신뢰구간 상한 < 0
    dec, rs = reasons(res)
    assert dec == "fail" and rs["metric.correctness"]["severity"] == "fail"
    assert "통계적으로 확실" in rs["metric.correctness"]["message"]


def test_big_drop_fails_regardless_of_interval():
    res = make_res(spread(10, 6))
    dec, rs = reasons(res, always_fail_drop_pp=3.0)   # -4%p 가 이 한도 이상이면 무조건 fail
    assert dec == "fail" and "무관하게" in rs["metric.correctness"]["message"]


def test_downgraded_warn_is_distinguishable_from_a_rule_that_was_warn_all_along():
    """#329: small_drop 이 fail 에서 낮춘 warn 은 사유에 표시가 남고 코멘트에서도 구분된다."""
    out = pol.decide(make_res(spread(10, 6)), make_policy())
    r = next(r for r in out["reasons"] if r["rule"] == "metric.correctness")
    assert r["severity"] == "warn" and r.get("downgraded_from") == "fail"
    server = {**out, "ids": {"decision": "d" * 32}, "comparison": {"delta": [], "advisory": []}}
    assert "(fail 에서 낮춤)" in pol.markdown(out)
    assert "(fail 에서 낮춤)" in cg.markdown(server, "https://arg.example", "p", "a" * 40, "b" * 40)
    plain = pol.load({"version": 1, "name": "t", "approval": {"dataset_digest": DIGEST, "thresholds_approved": True},
                      "rules": [{"metric": "correctness", "max_drop_pp": 3, "severity": "warn"}]})
    original = pol.decide(make_res(spread(10, 6)), plain)
    assert original["decision"] == "warn" and not any("downgraded_from" in r for r in original["reasons"])
    assert "낮춤" not in pol.markdown(original)


def test_control_without_change_passes():
    dec, rs = reasons(make_res(spread(0, 0)))
    assert dec == "pass" and not rs


def test_within_noise_is_still_ignored():
    res = make_res(spread(10, 6))
    res["comparison"]["delta"][0]["within_noise"] = True
    res["comparison"]["delta"] = [r for r in res["comparison"]["delta"] if r["name"] != "correctness_macro"]
    assert reasons(res)[0] == "pass"


def tiny_label_cases(extra_big_drop=False):
    """큰 라벨 두 개(각 40건)는 변화 없음, 아주 작은 라벨 둘(각 1건)이 뒤집힌다 -> 전체 정확도는 거의 그대로, 라벨 평균만 크게 하락."""
    cases = [("big1", 1.0, 1.0)] * 40 + [("big2", 1.0, 1.0)] * 40 + [("tiny1", 1.0, 0.0), ("tiny2", 1.0, 0.0)]
    if extra_big_drop:
        cases = [("big1", 1.0, 0.0)] * 12 + [("big1", 1.0, 1.0)] * 28 + [("big2", 1.0, 0.0)] * 12 + [("big2", 1.0, 1.0)] * 28 + [("tiny1", 1.0, 1.0)] * 2
    return cases


def test_macro_drop_from_tiny_labels_is_warn():
    res = make_res(tiny_label_cases())
    res["comparison"]["delta"][0]["within_noise"] = True      # 전체 정확도는 흔들림 범위 안
    dec, rs = reasons(res)
    assert dec == "warn"
    r = rs["metric.correctness_macro"]
    assert r["severity"] == "warn" and "건수가 적은 라벨" in r["message"]


def test_macro_drop_confirmed_by_large_labels_stays_fail():
    res = make_res(tiny_label_cases(extra_big_drop=True))
    res["comparison"]["delta"][0]["within_noise"] = True
    dec, rs = reasons(res)
    assert rs["metric.correctness_macro"]["severity"] == "fail" and dec == "fail"


def test_inconsistent_case_data_falls_back_to_old_rule():
    res = make_res(spread(0, 0), change=-6.0, macro=False)    # 요약은 -6%p 인데 케이스별 자료는 변화 없음
    dec, rs = reasons(res)
    assert dec == "fail" and rs["metric.correctness"]["severity"] == "fail"
    assert "->" not in rs["metric.correctness"]["message"]


def test_missing_or_few_cases_falls_back_to_old_rule():
    res = make_res(spread(10, 6))
    res.pop("cases_diff")
    assert reasons(res)[0] == "fail"
    few = make_res(spread(2, 0, n_total=20), macro=False)      # 케이스가 min_cases(30) 미만
    assert reasons(few)[0] == "fail"


def test_disabled_or_absent_small_drop_keeps_old_behavior():
    res = make_res(spread(10, 6))
    assert reasons(res, enabled=False)[0] == "fail"
    raw = pol.yaml.safe_load((ROOT / "policies" / "default.yaml").read_text(encoding="utf-8"))
    raw["approval"] = {"dataset_digest": DIGEST, "thresholds_approved": True}
    raw.pop("small_drop")
    assert pol.decide(res, pol.load(raw))["decision"] == "fail"


def test_unapproved_policy_is_still_not_ready():
    raw = pol.yaml.safe_load((ROOT / "policies" / "default.yaml").read_text(encoding="utf-8"))
    d = pol.decide(make_res(spread(10, 6)), pol.load(raw))
    assert d["decision"] == "not_ready"


def test_decision_is_deterministic():
    res = make_res(spread(10, 6))
    a = [r["message"] for r in pol.decide(res, make_policy())["reasons"]]
    b = [r["message"] for r in pol.decide(copy.deepcopy(res), make_policy())["reasons"]]
    assert a == b


@pytest.mark.parametrize("bad", [{"nope": 1}, {"enabled": "yes"}, {"metrics": ["latency"]}, {"confidence": 1.5},
                                 {"resamples": 5}, {"min_cases": 0}, {"always_fail_drop_pp": 0}, {"seed": 1.5}])
def test_invalid_small_drop_rejected(bad):
    raw = pol.yaml.safe_load((ROOT / "policies" / "default.yaml").read_text(encoding="utf-8"))
    raw["small_drop"] = bad
    with pytest.raises(pol.PolicyError):
        pol.load(raw)


def test_paired_ci_is_reproducible_and_covers_mean():
    diffs = [1.0] * 2 + [0.0] * 90 + [-1.0] * 8
    lo, hi = smalldrop.paired_ci(diffs, 0.95, 1000, 11)
    assert (lo, hi) == smalldrop.paired_ci(diffs, 0.95, 1000, 11)
    assert lo <= sum(diffs) / len(diffs) <= hi


def test_cases_diff_carries_category():
    def doc(cat_present):
        c = {"case_id": "x", "repeat_index": 1, "status": "passed", "metrics": [{"name": "correctness", "value": 1.0}], "prediction": "a"}
        if cat_present:
            c["category"] = "build_error"
        return {"cases": [c]}
    assert cp.cases_diff(doc(True), doc(True))[0]["category"] == "build_error"
    assert cp.cases_diff(doc(False), doc(False))[0]["category"] is None
