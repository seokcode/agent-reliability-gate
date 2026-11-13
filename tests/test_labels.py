"""라벨 체계 시험(#202): 단일 출처·labels.json 일치·새 라벨이 정답/accept/파싱/재채점에서 동작. 모델 호출 없음."""
import json
import pathlib

import pytest

from arg import common as ac, labels

ROOT = pathlib.Path(__file__).resolve().parents[1]
NEW = ["unsupported", "build_error", "not_found", "rate_exceeded"]


def test_every_label_has_definition_and_no_duplicates():
    assert len(set(labels.ALL)) == len(labels.ALL) == 13
    assert set(labels.DEFINITIONS) == set(labels.ALL)
    assert all(labels.DEFINITIONS[l].strip() for l in labels.ALL)


def test_compile_error_and_build_error_are_distinct():
    assert "compile_error" in labels.CORE and "build_error" in labels.ADDED
    assert labels.DEFINITIONS["compile_error"] != labels.DEFINITIONS["build_error"]


def test_ci_labels_json_matches_taxonomy():
    got = json.loads((ROOT / "data" / "ci" / "labels.json").read_text(encoding="utf-8"))
    assert sorted(set(got) - set(labels.LEGACY)) == sorted(labels.ALL)     # 예전 이름(network_timeout)만 추가로 허용
    assert labels.validate_labels([l for l in got if l not in labels.LEGACY]) == []
    assert labels.validate_labels(["compile_eror"]) == ["compile_eror"]


@pytest.mark.parametrize("name", NEW)
def test_new_label_parses_from_first_line(name):
    got, ev, mode = ac.parse_label_ex(f"{name}\nEvidence: x", labels.ALL)
    assert (got, mode) == (name, "first_line")


def test_no_label_is_a_substring_of_another():
    # parse_label_ex 는 첫 줄에 들어 있는 라벨 이름을 찾는다. 한 이름이 다른 이름에 포함되면 오인한다.
    for a in labels.ALL:
        for b in labels.ALL:
            assert a == b or a not in b


def test_new_labels_work_as_gold_and_accept_in_rescore(tmp_path):
    rescore = pytest.importorskip("arg.rescore")   # rescore 는 #209(accept·재채점) PR 에 있다. 그 PR 이 병합되기 전에는 건너뛴다
    rows = [{"id": "c1", "category": "x", "expected_root_cause": "not_found", "evidence": "sh: foo: command not found", "accept": ["build_error"]},
            {"id": "c2", "category": "x", "expected_root_cause": "rate_exceeded", "evidence": "429 Too Many Requests"}]
    p = tmp_path / "cases.jsonl"
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    p.with_name("labels.json").write_text(json.dumps(labels.ALL), encoding="utf-8")
    assert ac.accepted_labels(rows[0]) == {"not_found", "build_error"}
    raw = {"config": {"cases_file": str(p), "cases_digest": ac.cases_digest(p)},
           "calls": [{"case_id": "c1", "text": "build_error\nEvidence: x", "judge_scores": {}},
                     {"case_id": "c2", "text": "network_timeout\nEvidence: y", "judge_scores": {}}]}
    out, rep = rescore.rescore(raw, p)
    ok = {c["case_id"]: c["judge_scores"]["correctness"]["success"] for c in out["calls"]}
    assert ok == {"c1": True, "c2": False}


def test_accept_with_unregistered_label_is_rejected(tmp_path):
    rescore = pytest.importorskip("arg.rescore")
    rows = [{"id": "c1", "category": "x", "expected_root_cause": "not_found", "evidence": "e", "accept": ["made_up"]}]
    p = tmp_path / "cases.jsonl"
    p.write_text(json.dumps(rows[0]) + "\n", encoding="utf-8")
    p.with_name("labels.json").write_text(json.dumps(labels.ALL), encoding="utf-8")
    raw = {"config": {"cases_file": str(p), "cases_digest": "x"}, "calls": []}
    with pytest.raises(ValueError, match="labels.json"):
        rescore.rescore(raw, p)


def test_network_timeout_is_normalized_to_network_error():
    assert labels.normalize("network_timeout") == "network_error"
    assert labels.normalize("not_found") == "not_found"
    assert "network_error" in labels.CORE and "network_timeout" not in labels.ALL
