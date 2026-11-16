"""#245: input-length cap and cross-judge model differences in comparisons."""
import copy
import json
import pathlib

import pytest

from arg import compare as cp

FX = pathlib.Path(__file__).parent / "fixtures"


@pytest.fixture
def pair():
    b = json.loads((FX / "base.json").read_text(encoding="utf-8"))
    return b, copy.deepcopy(b)


def _set(doc, cap=None, truncated=None, cross=None):
    ev = doc["run"]["evaluator"]
    if cap is not None:
        ev["max_input_chars"] = cap
    if cross is not None:
        ev["judge_cross_model"] = cross
    if truncated is not None:
        doc["summary"].setdefault("usage", {})["input_truncated_rate"] = truncated
    return doc


def test_different_cap_with_truncated_inputs_is_not_comparable(pair):
    b, h = _set(pair[0], cap=0, truncated=0.0), _set(pair[1], cap=30000, truncated=0.25)
    c = cp.comparability(b, h)
    assert not c["comparable"] and any("입력 길이 상한" in r for r in c["reasons"])


def test_different_cap_without_truncation_stays_comparable(pair):
    b, h = _set(pair[0], cap=0, truncated=0.0), _set(pair[1], cap=30000, truncated=0.0)
    assert cp.comparability(b, h)["comparable"]


def test_old_results_without_cap_stay_comparable(pair):
    b, h = pair[0], _set(pair[1], cap=30000, truncated=0.5)
    assert cp.comparability(b, h)["comparable"]


def test_cross_judge_model_difference_is_advisory_only(pair):
    b, h = _set(pair[0], cross="solar-mini4"), _set(pair[1], cross="gpt-6-luna")
    out = cp.build(b, h)
    assert out["comparability"]["comparable"]
    assert any("교차 판정 모델이 다름" in a for a in out["advisory"])


def test_same_cross_judge_model_adds_no_note(pair):
    b, h = _set(pair[0], cross="gpt-6-luna"), _set(pair[1], cross="gpt-6-luna")
    assert not any("교차 판정" in a for a in cp.build(b, h)["advisory"])
