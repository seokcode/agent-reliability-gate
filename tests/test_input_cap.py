"""케이스 입력(로그) 길이 상한 시험(이슈 #201): 모든 모델에 같은 길이를 보내고, 잘렸다는 사실을 결과·비교·행렬에 남긴다. 모델 호출 없음."""
import copy
import json

import pytest

from arg import adapter, common as ac, compare as cp, matrix as mx


# ---------------------------------------------------------------- cap_input
def test_under_or_at_the_limit_is_untouched():
    text = "a" * 100
    assert ac.cap_input(text, 100) == (text, False, 100)
    assert ac.cap_input(text, 1000) == (text, False, 100)


def test_over_the_limit_keeps_head_and_tail_within_the_limit_and_reports_original_length():
    text = "H" * 500 + "M" * 20000 + "T" * 5000        # 원래 25,500자
    out, cut, n = ac.cap_input(text, 10000)
    assert cut is True and n == 25500
    assert len(out) <= 10000                              # 모든 모델에 같은 길이: 상한을 넘지 않는다
    assert out.startswith("H" * 500)                      # 앞부분 보존(20% = 2,000자)
    assert out.endswith("T" * 5000)                       # 실패 원인은 끝에 많다: 뒷부분 보존
    assert "입력 길이 상한으로 중간 생략" in out


def test_zero_disables_the_cap_and_none_is_safe():
    big = "x" * 200000
    assert ac.cap_input(big, 0) == (big, False, 200000)
    assert ac.cap_input(None, 100) == (None, False, 0)
    assert ac.cap_input("", 100) == ("", False, 0)


def test_tiny_limit_never_raises_and_never_exceeds_the_marker_plus_head():
    out, cut, _ = ac.cap_input("z" * 1000, 10)
    assert cut is True and out.startswith("zz")           # 상한이 표식보다 작아도 오류 없이 앞부분 + 표식


def test_default_limit_is_30000_chars():
    assert ac.DEFAULT_MAX_INPUT_CHARS == 30000


# ---------------------------------------------------------------- 어댑터 · 비교 · 행렬
def _raw(tmp_path, calls):
    cf = tmp_path / "cases.jsonl"
    ids = sorted({c["case_id"] for c in calls})
    cf.write_text("".join(json.dumps({"id": i, "category": "zero", "expected_root_cause": "zero", "evidence": "a=1 b=2"}) + "\n" for i in ids), encoding="utf-8")
    full = [{"rep": 1, "category": "zero", "prompt_tokens": 50, "completion_tokens": 3, "cost_header": None, "latency_ms": 5.0,
             "text": "zero", "label": "zero", "label_mode": "first_line", "finish_reason": "stop",
             "judge_scores": {"correctness": {"score": 1.0, "success": True}}, **c} for c in calls]
    cfg = {"cases_file": str(cf), "dataset_id": "t", "n_cases": len(ids), "model": "m", "prompt": "p", "repeats": 1, "temperature": 0, "max_tokens": 120,
           "max_input_chars": 30000, "judge_model": "none", "agent_price_registered": False, "runner": "deepeval", "run_id": "r", "ref": "head",
           "created_at": "2026-11-13T00:00:00Z"}
    return {"config": cfg, "calls": full, "judge_usage": {"calls": 0, "cost": 0.0, "cost_known": True, "prompt_tokens": 0, "completion_tokens": 0}}


def test_adapter_counts_input_truncated_calls_and_stays_schema_valid(tmp_path):
    raw = _raw(tmp_path, [{"case_id": "a", "input_truncated": True, "input_chars": 92000},
                          {"case_id": "b", "input_truncated": False, "input_chars": 900},
                          {"case_id": "c", "input_truncated": False, "input_chars": 400},
                          {"case_id": "d", "input_truncated": False, "input_chars": 300}])
    doc = adapter.convert(raw, route=False)
    adapter.validate(doc)
    u = doc["summary"]["usage"]
    assert u["n_input_truncated"] == 1 and u["input_truncated_rate"] == 0.25


def test_old_raw_files_without_the_field_report_unknown_not_zero(tmp_path):
    doc = adapter.convert(_raw(tmp_path, [{"case_id": "a"}]), route=False)
    adapter.validate(doc)
    u = doc["summary"]["usage"]
    assert u["n_input_truncated"] is None and u["input_truncated_rate"] is None     # 모르는 것을 0 건으로 보이지 않는다


def test_compare_and_matrix_warn_about_input_truncation(tmp_path):
    ok = adapter.convert(_raw(tmp_path, [{"case_id": "a", "input_truncated": False, "input_chars": 10}]), route=False)
    cut = copy.deepcopy(ok)
    cut["run"]["run_id"] = "cut"
    cut["summary"]["usage"]["input_truncated_rate"] = 0.1
    adv = cp.compare(ok, cut)["comparison"]["advisory"]
    assert any("head 입력의 10%가 길이 상한에 잘렸다" in a and "--max-input-chars" in a for a in adv)
    assert not any("길이 상한" in a for a in cp.compare(ok, ok)["comparison"]["advisory"])
    notes = " ".join(mx.build([ok, cut])["notes"])
    assert "`cut` 는 입력의 10%가 길이 상한에 잘렸다" in notes
