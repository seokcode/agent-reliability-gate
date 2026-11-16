"""LogSage 라벨링 보조(arg/datasets/logsage_labels.py): 투표 파싱, kappa, 라벨 파일 검증, 근거 위치 채점. 모델 호출 없음."""
import json
import pathlib

import pytest

from arg.datasets import logsage_labels as ll

LABEL_FILE = pathlib.Path(__file__).resolve().parents[1] / "data" / "logsage" / "labels.jsonl"


def test_parse_votes_ignores_unknown_ids_labels_and_junk():
    text = ('prose {"id": "a", "label": "test_failure", "reason": "r"}\n'
            '{"id": "b", "label": "not_a_label", "reason": "r"}\n'
            '{"id": "zzz", "label": "other", "reason": "r"}\n{broken\n'
            '{"id": "a", "label": "other", "reason": "dup"}')
    v = ll.parse_votes(text, ["a", "b"])
    assert list(v) == ["a"] and v["a"]["label"] == "test_failure"           # 첫 투표만, 체계 밖 라벨 제외


def test_agreement_perfect_and_chance_and_disagree_list():
    a = {"1": "x", "2": "y", "3": "x", "4": "y"}
    assert ll.agreement(a, dict(a))["kappa"] == 1.0
    b = {"1": "x", "2": "x", "3": "y", "4": "y"}
    r = ll.agreement(a, b)
    assert r["raw"] == 0.5 and r["kappa"] == pytest.approx(0.0) and r["disagree"] == ["2", "3"]


def test_agreement_degenerate_single_label_has_no_kappa():
    r = ll.agreement({"1": "x", "2": "x"}, {"1": "x", "2": "x"})
    assert r["raw"] == 1.0 and r["kappa"] is None
    assert ll.agreement({}, {"1": "x"})["n"] == 0


def test_agreement_known_kappa_value():
    a = {str(i): l for i, l in enumerate(["x"] * 6 + ["y"] * 4)}
    b = {str(i): l for i, l in enumerate(["x"] * 5 + ["y"] * 1 + ["y"] * 3 + ["x"] * 1)}
    r = ll.agreement(a, b)                      # po=.8, pe=.6*.6+.4*.4=.52 -> kappa=.28/.48
    assert r["raw"] == pytest.approx(0.8) and r["kappa"] == pytest.approx(0.28 / 0.48)


def _row(**kw):
    base = {"id": "c1", "label": "other", "status": "provisional", "labelers": {"claude": "other", "m": "other"}, "agreed": True, "note": ""}
    return {**base, **kw}


def test_build_rows_marks_agreement_and_provisional():
    votes = {"claude": {"c1": "other", "c2": "test_failure"}, "m": {"c1": "other", "c2": "build_error"}}
    rows = ll.build_rows(["c1", "c2"], votes, {"c1": ("other", ""), "c2": ("test_failure", "tests ran and failed")})
    assert [r["agreed"] for r in rows] == [True, False] and all(r["status"] == "provisional" for r in rows)
    assert ll.validate_rows(rows) == []


@pytest.mark.parametrize("row,frag", [
    (_row(label="bogus"), "체계 밖"),
    (_row(status="final"), "status"),
    (_row(note="a\nb"), "여러 줄"),
    (_row(agreed=False, note=""), "조정 메모"),
    (_row(note="x" * 300), "길거나"),
    (_row(note="leaked line of log text"), "원문"),
])
def test_validate_rows_flags_problems(row, frag):
    errs = ll.validate_rows([row], banned_fragments=["leaked line of log text"])
    assert any(frag in e for e in errs)


def test_validate_rows_flags_duplicate_ids():
    assert any("중복" in e for e in ll.validate_rows([_row(), _row()]))


LOG = "\n".join(["setup step ok", "installing deps", "Error: cannot find module 'foo-bar-baz'", "npm ERR! code E404", "Process completed with exit code 1"])


def test_locate_hit_inside_region():
    out = 'not_found\nEvidence: "Error: cannot find module \'foo-bar-baz\'"'
    r = ll.locate(out, LOG, (3, 4))
    assert r == {"quotes": 1, "located": 1, "in_region": 1, "measurable": True, "hit_any": True, "all_in": True}


def test_locate_quote_outside_region_and_mixed():
    out = 'other\nEvidence: "Process completed with exit code 1" and "npm ERR! code E404"'
    r = ll.locate(out, LOG, (3, 4))
    assert r["located"] == 2 and r["in_region"] == 1 and r["hit_any"] and not r["all_in"]
    r2 = ll.locate('other\nEvidence: "Process completed with exit code 1"', LOG, (3, 4))
    assert not r2["hit_any"] and r2["located"] == 1


def test_locate_unmeasurable_and_hallucinated_quote():
    assert ll.locate("other", LOG, (3, 4))["measurable"] is False
    r = ll.locate('other\nEvidence: "this text is not in the log at all"', LOG, (3, 4))
    assert r["measurable"] and r["located"] == 0 and not r["hit_any"] and not r["all_in"]


def test_committed_label_file_is_valid_and_has_no_log_text():
    if not LABEL_FILE.exists():
        pytest.skip("label file not generated yet")
    rows = [json.loads(x) for x in LABEL_FILE.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 94 and ll.validate_rows(rows) == []
    assert all(set(r) == {"id", "label", "status", "labelers", "agreed", "note"} for r in rows)


def test_locate_reads_classify_p1_json_answers():
    log = "step one\nnpm ERR! code ERESOLVE could not resolve dependency\nexit 1"
    out = '{"label": "dependency_conflict", "evidence": "npm ERR! code ERESOLVE could not resolve dependency", "confidence": 0.9}'
    r = ll.locate(out, log, (2, 2))
    assert r["measurable"] and r["located"] == 1 and r["hit_any"] and r["all_in"]
    assert ll.locate('{"label": "other", "evidence": ""}', log, (2, 2))["measurable"] is False
