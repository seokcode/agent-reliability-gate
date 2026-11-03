"""11/3 Claude Haiku 5.5 실제 호출에서 드러난 측정 결함의 회귀 시험(이슈 #143): 풀이 뒤 마지막 줄에 답하는 모델, 출력 상한에 잘린 응답. 모델 호출 없음."""
import copy
import json
import pathlib

import pytest

from arg import adapter, common as ac, compare as cp, matrix as mx

LABELS = ["zero", "one", "two"]


# ---------------------------------------------------------------- 라벨 파서
@pytest.mark.parametrize("text,label,mode", [
    ("zero", "zero", "first_line"),
    ("one", "one", "first_line"),
    ("One.", "one", "first_line"),
    ("Label: two\nEvidence: x", "two", "first_line"),
    ("`one`", "one", "first_line"),
    ("23 mod 3 = 2, 20 mod 3 = 2, product mod 3 = 1.\n\none", "one", "last_line"),     # 풀이 후 마지막 줄에 답 (Claude Haiku 5.5 의 실제 응답 형태)
    ("32 mod 3 = 2, 64 mod 3 = 1.\n\nTwo.", "two", "last_line"),
    ("I think the answer is probably zero or one", "", "unparsed"),                       # 마지막 줄이 라벨과 정확히 같을 때만 인정(문장 속 단어는 인정하지 않는다)
    ("", "", "unparsed"),
])
def test_parse_label_ex_modes(text, label, mode):
    got, _, m = ac.parse_label_ex(text, LABELS)
    assert m == mode
    if mode != "unparsed":
        assert got == label


def test_unparsed_keeps_the_old_behaviour_of_returning_the_raw_first_line():
    label, _, mode = ac.parse_label_ex("The remainder is 2 so the answer is two", LABELS)
    assert mode == "first_line" and label == "two"                                       # 첫 줄에 라벨이 하나만 들어 있으면 예전처럼 인정(하위 호환)
    label, _, mode = ac.parse_label_ex("zero one two", LABELS)
    assert mode == "unparsed" and label == "zero one two"                                # 여러 라벨이 섞이면 모호하므로 인정하지 않는다


def test_parse_label_signature_is_unchanged_for_existing_callers():
    assert ac.parse_label("one\nbecause", LABELS) == ("one", "because")
    assert ac.parse_label("work...\none", LABELS)[0] == "one"


# ---------------------------------------------------------------- 어댑터: 형식 준수 · 잘림
def _raw(tmp_path, calls, max_tokens=120):
    cf = tmp_path / "cases.jsonl"
    ids = sorted({c["case_id"] for c in calls})
    cf.write_text("".join(json.dumps({"id": i, "category": "zero", "expected_root_cause": "zero", "evidence": "a=1 b=2"}) + "\n" for i in ids), encoding="utf-8")
    full = []
    for c in calls:
        full.append({"rep": 1, "category": "zero", "prompt_tokens": 50, "completion_tokens": 3, "cost_header": None, "latency_ms": 5.0,
                     "judge_scores": {"correctness": {"score": 1.0 if c.get("label") == "zero" else 0.0, "success": c.get("label") == "zero"}}, **c})
    cfg = {"cases_file": str(cf), "dataset_id": "t", "n_cases": len(ids), "model": "m", "prompt": "p", "repeats": 1, "temperature": 0, "max_tokens": max_tokens,
           "judge_model": "none", "agent_price_registered": False, "runner": "deepeval", "run_id": "r", "ref": "head", "created_at": "2026-11-03T00:00:00Z"}
    return {"config": cfg, "calls": full, "judge_usage": {"calls": 0, "cost": 0.0, "cost_known": True, "prompt_tokens": 0, "completion_tokens": 0}}


def test_format_compliance_metric_counts_first_line_answers_only(tmp_path):
    raw = _raw(tmp_path, [{"case_id": "a", "text": "zero", "label": "zero", "label_mode": "first_line"},
                          {"case_id": "b", "text": "work\nzero", "label": "zero", "label_mode": "last_line"}])
    doc = adapter.convert(raw, route=False)
    adapter.validate(doc)
    m = next(x for x in doc["summary"]["metrics"] if x["name"] == "format_compliance")
    assert m["mean"] == 0.5
    cm = [x for c in doc["cases"] for x in c["metrics"] if x["name"] == "format_compliance"]
    assert [x["value"] for x in cm] == [1.0, 0.0] and "last_line" in cm[1]["reason"]


def test_old_raw_files_without_label_mode_get_no_format_metric(tmp_path):
    doc = adapter.convert(_raw(tmp_path, [{"case_id": "a", "text": "zero", "label": "zero"}]), route=False)
    adapter.validate(doc)
    assert all(x["name"] != "format_compliance" for x in doc["summary"]["metrics"])


def test_truncated_calls_are_counted_by_finish_reason_or_by_hitting_the_cap(tmp_path):
    raw = _raw(tmp_path, [
        {"case_id": "a", "text": "", "label": "", "label_mode": "unparsed", "finish_reason": "length", "completion_tokens": 120},
        {"case_id": "b", "text": "zero", "label": "zero", "label_mode": "first_line", "finish_reason": "stop"},
        {"case_id": "c", "text": "", "label": "", "label_mode": "unparsed", "completion_tokens": 120},       # finish_reason 없는 예전 원본: 상한 도달로 추정
        {"case_id": "d", "text": "zero", "label": "zero", "label_mode": "first_line"}])
    u = adapter.convert(raw, route=False)["summary"]["usage"]
    assert u["n_truncated"] == 2 and u["truncated_rate"] == 0.5


def test_compare_warns_when_a_run_was_cut_off_by_the_output_cap(tmp_path):
    ok = adapter.convert(_raw(tmp_path, [{"case_id": "a", "text": "zero", "label": "zero", "label_mode": "first_line", "finish_reason": "stop"}]), route=False)
    cut = copy.deepcopy(ok)
    cut["summary"]["usage"]["truncated_rate"] = 0.67
    adv = cp.compare(ok, cut)["comparison"]["advisory"]
    assert any("head 응답의 67%가 출력 상한" in a and "--max-tokens" in a for a in adv)
    assert not any("출력 상한" in a for a in cp.compare(ok, ok)["comparison"]["advisory"])


def test_matrix_notes_truncated_rows(tmp_path):
    a = adapter.convert(_raw(tmp_path, [{"case_id": "a", "text": "zero", "label": "zero", "label_mode": "first_line", "finish_reason": "stop"}]), route=False)
    b = copy.deepcopy(a)
    b["run"]["run_id"] = "cut"
    b["summary"]["usage"]["truncated_rate"] = 0.9
    notes = " ".join(mx.build([a, b])["notes"])
    assert "`cut` 는 응답의 90%가 출력 상한에 잘렸다" in notes
