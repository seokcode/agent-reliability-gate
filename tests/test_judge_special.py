"""백준식 판정 보강 시험(#209): 정답 허용 목록(accept)·공개/비공개 분리·재채점·판정 분류. 모델 호출 없음."""
import json

import pytest

from arg import adapter, cli, common as ac, rescore, splitting

LABELS = ["dependency_conflict", "image_pull_error", "missing_secret_or_config", "other", "unsupported"]


def _cases(tmp_path, rows, labels=LABELS, name="cases.jsonl"):
    p = tmp_path / name
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    p.with_name("labels.json").write_text(json.dumps(labels), encoding="utf-8")
    return p


def _row(i, label, accept=None, evidence=None):
    r = {"id": f"c{i}", "category": label, "expected_root_cause": label, "evidence": evidence or f"log {i}"}
    if accept is not None:
        r["accept"] = accept
    return r


# ---------------------------------------------------------------- accept(스페셜 저지)
def test_accepted_labels_is_expected_plus_accept():
    assert ac.accepted_labels({"expected_root_cause": "a"}) == {"a"}
    assert ac.accepted_labels({"expected_root_cause": " a ", "accept": ["b", " c "]}) == {"a", "b", "c"}
    assert ac.accepted_labels({"expected_root_cause": "a", "accept": None}) == {"a"}


def test_digest_is_unchanged_without_accept_and_changes_with_it(tmp_path):
    plain = [_row(0, "other"), _row(1, "unsupported")]
    d0 = ac.cases_digest(_cases(tmp_path, plain, name="a.jsonl"))
    # accept 가 없거나 빈 목록이면 지문이 같다(기존 데이터셋의 지문 보존)
    assert d0 == ac.cases_digest(_cases(tmp_path, [_row(0, "other", accept=[]), _row(1, "unsupported", accept=None)], name="b.jsonl"))
    d1 = ac.cases_digest(_cases(tmp_path, [_row(0, "other", accept=["unsupported"]), _row(1, "unsupported")], name="c.jsonl"))
    assert d1 != d0                                                       # 정답의 정의가 바뀌면 다른 데이터셋이다
    # accept 의 순서는 지문에 영향을 주지 않는다
    assert ac.cases_digest(_cases(tmp_path, [_row(0, "other", accept=["unsupported", "dependency_conflict"])], name="d.jsonl")) == \
        ac.cases_digest(_cases(tmp_path, [_row(0, "other", accept=["dependency_conflict", "unsupported"])], name="e.jsonl"))


# ---------------------------------------------------------------- 재채점
def _raw(tmp_path, cases_path, calls):
    full = []
    for c in calls:
        full.append({"rep": 1, "category": "other", "prompt_tokens": 50, "completion_tokens": 3, "cost_header": None, "latency_ms": 5.0,
                     "label_mode": "first_line", "finish_reason": "stop",
                     "judge_scores": {"correctness": {"score": 0.0, "success": False, "reason": "old"}, "evidence": {"score": 0.9, "success": True}}, **c})
    cfg = {"cases_file": str(cases_path), "dataset_id": "t", "n_cases": len({c["case_id"] for c in calls}), "model": "m", "prompt": "p", "repeats": 1,
           "temperature": 0, "max_tokens": 120, "judge_model": "none", "agent_price_registered": False, "runner": "deepeval", "run_id": "r",
           "ref": "head", "created_at": "2026-11-13T00:00:00Z", "cases_digest": ac.cases_digest(cases_path)}
    return {"config": cfg, "calls": full, "judge_usage": {"calls": 0, "cost": 0.0, "cost_known": True, "prompt_tokens": 0, "completion_tokens": 0}}


def test_rescore_changes_the_verdict_with_accept_without_any_model_call(tmp_path):
    old = _cases(tmp_path, [_row(0, "other"), _row(1, "dependency_conflict")], name="old.jsonl")
    raw = _raw(tmp_path, old, [{"case_id": "c0", "text": "unsupported"}, {"case_id": "c1", "text": "dependency_conflict"}])
    new = _cases(tmp_path, [_row(0, "other", accept=["unsupported"]), _row(1, "dependency_conflict")], name="new.jsonl")
    out, rep = rescore.rescore(raw, new)
    cs = {c["case_id"]: c for c in out["calls"]}
    assert cs["c0"]["judge_scores"]["correctness"]["success"] is True and "accept=['unsupported']" in cs["c0"]["judge_scores"]["correctness"]["reason"]
    assert cs["c1"]["judge_scores"]["correctness"]["success"] is True
    assert rep["verdict_changed"] == 2 and rep["old_digest"] != rep["new_digest"] and out["config"]["cases_digest"] == rep["new_digest"]
    assert out["config"]["rescored_from"]["cases_digest"] == raw["config"]["cases_digest"]
    assert cs["c0"]["judge_scores"]["evidence"]["score"] == 0.9            # 다른 점수는 그대로
    assert raw["calls"][0]["judge_scores"]["correctness"]["success"] is False        # 원본은 바뀌지 않는다
    adapter.validate(adapter.convert(out, route=False))                     # 재채점한 원본도 그대로 변환·스키마 검증을 통과한다


def test_rescore_reparses_with_a_new_label_set_and_reports_dropped_and_not_evaluated(tmp_path):
    old = _cases(tmp_path, [_row(0, "other"), _row(1, "other")], labels=["other", "dependency_conflict"], name="old.jsonl")
    raw = _raw(tmp_path, old, [{"case_id": "c0", "text": "unsupported", "label": "unsupported", "label_mode": "unparsed"},
                               {"case_id": "c1", "text": "other"}])
    new = _cases(tmp_path, [_row(0, "unsupported"), _row(2, "other")], name="new.jsonl")           # c1 은 사라지고 c2 는 새로 생겼다
    out, rep = rescore.rescore(raw, new)
    assert [c["case_id"] for c in out["calls"]] == ["c0"] and out["calls"][0]["label"] == "unsupported" and out["calls"][0]["label_mode"] == "first_line"
    assert out["calls"][0]["judge_scores"]["correctness"]["success"] is True
    assert rep["dropped_cases"] == ["c1"] and rep["not_evaluated_cases"] == ["c2"] and out["config"]["n_cases"] == 1


def test_rescore_rejects_accept_labels_outside_the_label_set_and_flags_changed_evidence(tmp_path):
    old = _cases(tmp_path, [_row(0, "other", evidence="old log")], name="old.jsonl")
    raw = _raw(tmp_path, old, [{"case_id": "c0", "text": "other"}])
    with pytest.raises(ValueError, match="labels.json"):
        rescore.rescore(raw, _cases(tmp_path, [_row(0, "other", accept=["typo_label"])], name="bad.jsonl"))
    _, rep = rescore.rescore(raw, _cases(tmp_path, [_row(0, "other", evidence="new log")], name="ev.jsonl"))
    assert rep["evidence_changed_calls"] == 1


def test_cli_rescore_and_errors(tmp_path):
    old = _cases(tmp_path, [_row(0, "other")], name="old.jsonl")
    raw = tmp_path / "x.raw.json"
    raw.write_text(json.dumps(_raw(tmp_path, old, [{"case_id": "c0", "text": "unsupported"}])), encoding="utf-8")
    new = _cases(tmp_path, [_row(0, "other", accept=["unsupported"])], name="new.jsonl")
    out = tmp_path / "x2.raw.json"
    assert cli.main(["rescore", "--raw", str(raw), "--cases", str(new), "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["calls"][0]["judge_scores"]["correctness"]["success"] is True
    assert cli.main(["rescore", "--raw", str(raw), "--cases", str(tmp_path / "missing.jsonl"), "--out", str(out)]) == 2


# ---------------------------------------------------------------- 공개/비공개 분리
def _many(n=300):
    return [_row(i, LABELS[i % len(LABELS)]) for i in range(n)]


def test_split_is_deterministic_disjoint_and_complete():
    rows = _many()
    a1, h1 = splitting.split_cases(rows, 0.3, 7)
    a2, h2 = splitting.split_cases(rows, 0.3, 7)
    assert [r["id"] for r in a1] == [r["id"] for r in a2] and [r["id"] for r in h1] == [r["id"] for r in h2]
    assert not ({r["id"] for r in a1} & {r["id"] for r in h1}) and len(a1) + len(h1) == len(rows)
    assert 0.2 < len(h1) / len(rows) < 0.4                              # 대략 30%
    assert [r["id"] for r in splitting.split_cases(rows, 0.3, 8)[1]] != [r["id"] for r in h1]     # 시드가 다르면 다르게 나뉜다


def test_split_assignment_is_stable_when_cases_are_added():
    rows = _many(200)
    _, h_before = splitting.split_cases(rows, 0.3, 3)
    _, h_after = splitting.split_cases(rows + [_row(i, "other") for i in range(1000, 1100)], 0.3, 3)
    assert {r["id"] for r in h_before} <= {r["id"] for r in h_after}     # 케이스를 더해도 기존 케이스의 배정은 안 바뀐다


def test_split_rejects_bad_input():
    with pytest.raises(ValueError):
        splitting.split_cases(_many(10), 0, 1)
    with pytest.raises(ValueError):
        splitting.split_cases(_many(10), 1.5, 1)
    with pytest.raises(ValueError, match="중복"):
        splitting.split_cases([_row(0, "other"), _row(0, "other")], 0.3, 1)


def test_write_split_records_digests_labels_and_warns_when_a_label_is_missing_in_hidden(tmp_path):
    src = _cases(tmp_path, _many(300))
    info = splitting.write_split(src, tmp_path / "out", 0.3, 5)
    assert info["public"]["digest"] != info["hidden"]["digest"] and info["public"]["n"] + info["hidden"]["n"] == 300 and not info["warnings"]
    assert (tmp_path / "out" / "labels.json").exists() and (tmp_path / "out" / "cases.split.json").exists()
    assert ac.cases_digest(tmp_path / "out" / "cases.hidden.jsonl") == info["hidden"]["digest"]      # 쓴 파일의 지문이 기록과 같다
    tiny = splitting.write_split(_cases(tmp_path, _many(6), name="tiny.jsonl"), tmp_path / "t", 0.2, 1)
    assert tiny["warnings"]                                               # 케이스가 적으면 비공개에 없는 라벨/빈 쪽을 경고한다


def test_cli_split(tmp_path):
    src = _cases(tmp_path, _many(120))
    assert cli.main(["split", "--cases", str(src), "--out-dir", str(tmp_path / "s"), "--seed", "2"]) == 0
    assert cli.main(["split", "--cases", str(src), "--out-dir", str(tmp_path / "s"), "--hidden-frac", "2"]) == 2
    assert cli.main(["split", "--cases", str(tmp_path / "none.jsonl"), "--out-dir", str(tmp_path / "s")]) == 2


# ---------------------------------------------------------------- 판정 분류
def test_verdicts_separate_wrong_format_error_and_output_truncation(tmp_path):
    cp = _cases(tmp_path, [_row(i, "other") for i in range(5)])
    ok = {"success": True, "score": 1.0}
    bad = {"success": False, "score": 0.0}
    raw = _raw(tmp_path, cp, [
        {"case_id": "c0", "text": "other", "judge_scores": {"correctness": ok}},
        {"case_id": "c1", "text": "unsupported", "judge_scores": {"correctness": bad}},
        {"case_id": "c2", "text": "I think", "label_mode": "unparsed", "judge_scores": {"correctness": bad}},
        {"case_id": "c3", "text": "", "label_mode": "unparsed", "finish_reason": "length", "judge_scores": {"correctness": bad}},   # 잘림이 원인
        {"case_id": "c4", "text": "other", "judge_scores": {"correctness": ok}}])
    doc = adapter.convert(raw, route=False)
    adapter.validate(doc)
    u = doc["summary"]["usage"]
    assert u["verdicts"] == {"correct": 2, "wrong": 1, "format_error": 1, "output_truncated": 1}
    assert sum(u["verdicts"].values()) == u["n_calls"] == 5


def test_verdicts_for_old_raw_without_label_mode_only_split_correct_and_wrong(tmp_path):
    cp = _cases(tmp_path, [_row(0, "other"), _row(1, "other")])
    raw = _raw(tmp_path, cp, [{"case_id": "c0", "text": "other", "judge_scores": {"correctness": {"success": True, "score": 1.0}}},
                              {"case_id": "c1", "text": "x", "judge_scores": {"correctness": {"success": False, "score": 0.0}}}])
    for c in raw["calls"]:
        c.pop("label_mode")                                              # 형식 필드가 없던 예전 원본
    v = adapter.convert(raw, route=False)["summary"]["usage"]["verdicts"]
    assert v == {"correct": 1, "wrong": 1, "format_error": 0, "output_truncated": 0}


# ---------------------------------------------------------------- 실행기의 correctness 규칙(모델 호출 없이 직접)
def _metric_case(text, expected, accept=None):
    from deepeval.test_case import LLMTestCase
    return LLMTestCase(input="log", actual_output=text, expected_output=expected, **({"metadata": {"accept": accept}} if accept is not None else {}))


def test_runner_metric_accepts_expected_or_accept_and_keeps_the_old_reason_without_accept():
    from arg.runner import make_exact_label_metric
    m = make_exact_label_metric(LABELS)()
    assert m.measure(_metric_case("other", "other")) == 1.0 and m.reason == "pred='other' expected='other'"          # 기존 형식 그대로
    assert m.measure(_metric_case("unsupported", "other")) == 0.0 and m.is_successful() is False
    assert m.measure(_metric_case("unsupported", "other", accept=["unsupported"])) == 1.0
    assert m.reason == "pred='unsupported' expected='other' accept=['unsupported']"
    assert m.measure(_metric_case("image_pull_error", "other", accept=["unsupported"])) == 0.0                       # accept 밖의 라벨은 오답
    assert m.measure(_metric_case("other", "other", accept=[])) == 1.0 and m.reason == "pred='other' expected='other'"


def test_runner_metric_and_rescore_agree_on_the_same_answers(tmp_path):
    """실행기와 재채점이 같은 규칙으로 채점해야 한다(같은 응답은 어느 경로로 채점해도 같은 판정)."""
    from arg.runner import make_exact_label_metric
    cases = [_row(0, "other", accept=["unsupported"]), _row(1, "dependency_conflict"), _row(2, "unsupported")]
    cp = _cases(tmp_path, cases)
    answers = {"c0": "unsupported", "c1": "other", "c2": "unsupported"}
    raw = _raw(tmp_path, cp, [{"case_id": k, "text": v} for k, v in answers.items()])
    out, _ = rescore.rescore(raw, cp)
    got = {c["case_id"]: c["judge_scores"]["correctness"]["success"] for c in out["calls"]}
    m = make_exact_label_metric(LABELS)()
    want = {c["id"]: bool(m.measure(_metric_case(answers[c["id"]], c["expected_root_cause"], c.get("accept") or []))) for c in cases}
    assert got == want == {"c0": True, "c1": False, "c2": True}
