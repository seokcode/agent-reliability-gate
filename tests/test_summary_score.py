"""참고용 요약 점수(0~100): 균등 평균, 품질 지표만, 판정에 쓰지 않는다(현장 피드백 '100 → 80' 요구)."""
import pytest

from arg import ci_gate as cg
from arg import policy as pol
from arg import summary_score as ss


def rows(**kw):
    return [{"name": k, "base": v[0], "head": v[1]} for k, v in kw.items()]


def test_equal_mean_of_quality_metrics_and_names_used():
    s = ss.summary(rows(correctness=(0.8, 0.6), evidence_combined=(0.9, 0.7), safety=(1.0, 1.0), cost=(0.1, 0.9)))
    assert s["metrics"] == ["correctness", "evidence_combined", "safety"]          # cost 는 품질이 아니라 뺀다
    assert s["base"] == pytest.approx((0.8 + 0.9 + 1.0) / 3 * 100)
    assert s["head"] == pytest.approx((0.6 + 0.7 + 1.0) / 3 * 100)
    assert s["change"] == pytest.approx(s["head"] - s["base"]) and s["weighting"] == "equal"


def test_requires_correctness_and_two_metrics():
    assert ss.summary(rows(evidence_combined=(0.9, 0.7), safety=(1.0, 1.0))) is None      # correctness 없음
    assert ss.summary(rows(correctness=(0.8, 0.6))) is None                               # 지표 1개
    assert ss.summary([]) is None and ss.summary(None) is None


def test_metric_missing_on_one_side_is_left_out_not_zero():
    s = ss.summary(rows(correctness=(0.8, 0.6), safety=(1.0, 1.0), evidence_combined=(0.9, None)))
    assert s["metrics"] == ["correctness", "safety"]


@pytest.mark.parametrize("bad", [(1.5, 0.5), (-0.1, 0.5), (True, 0.5), ("0.8", 0.5)])
def test_out_of_range_or_non_numeric_values_are_ignored(bad):
    s = ss.summary(rows(correctness=(0.8, 0.6), safety=(1.0, 1.0), format_compliance=bad))
    assert s["metrics"] == ["correctness", "safety"]


def test_line_mentions_reference_only_and_metrics():
    text = ss.line(ss.summary(rows(correctness=(0.847, 0.694), safety=(1.0, 1.0))))
    assert "참고용" in text and "판정에는 쓰지 않음" in text and "correctness, safety" in text and "→" in text
    assert ss.line(None) is None


def test_pr_comment_shows_the_line_above_the_table():
    res = {"decision": "fail", "ids": {"decision": "d" * 12}, "reasons": [],
           "comparison": {"advisory": [], "delta": [
               {"name": "correctness", "base": 0.97, "head": 0.83, "change": -13.9, "change_kind": "pp", "within_noise": False},
               {"name": "safety", "base": 1.0, "head": 1.0, "change": 0.0, "change_kind": "pp", "within_noise": True}]}}
    md = cg.markdown(res, "https://arg.example", "p", "a" * 40, "b" * 40)
    assert md.index("요약 점수") < md.index("| 지표 |")
    assert "base 98.5 → head 91.5" in md


def test_policy_decision_does_not_read_the_summary_score():
    """결정은 지표별 규칙으로만 낸다: 요약 점수 모듈은 정책 모듈이 가져오지 않는다."""
    assert not hasattr(pol, "summary_score") and "summary_score" not in open(pol.__file__, encoding="utf-8").read()
