"""결정 트리(arg/tree): 형식·검증·순회·경로 비교·초안 생성·추출·시험 요약·승인. 모델 호출 없음(가짜 llm 주입)."""
import json
import pathlib

import pytest

from arg.tree import TreeError, digest, label_set_digest, load, loads
from arg.tree import approve as ap
from arg.tree import draft, extract, report, walk
from arg.tree.check import check

EX = pathlib.Path(__file__).resolve().parents[1] / "trees" / "example-ci-failure.yaml"

SECRET_LOG = "Run deploy\nError: Request failed with status code 401: Bad credentials\nProcess completed with exit code 1."
PERM_LOG = "Run deploy\nHttpError: Resource not accessible by integration (403 Forbidden)\n"
WRAP_LOG = "Run build\n##[error]Process completed with exit code 1."
OTHER_LOG = "Run lint\nerror: line too long (E501)\n"


def tree():
    return load(EX)


def model_ans(answer, quote):
    return lambda node, log: (answer, quote)


def test_example_tree_passes_check_with_no_errors():
    r = check(tree())
    assert r["ok"], r["errors"]
    assert r["depth"] == 4 and r["warnings"] == []


def test_digest_ignores_order_and_comments_and_label_set_digest_ignores_order():
    t = tree()
    text = EX.read_text(encoding="utf-8")
    assert digest(loads("# 주석\n" + text)) == digest(t)
    assert label_set_digest(["b", "a"]) == label_set_digest(["a", "b"]) != label_set_digest(["a"])


def mut(**kw):
    d = tree().to_dict()
    for k, v in kw.items():
        d[k] = v
    from arg.tree.schema import parse
    return parse(d)


def test_check_reports_structure_errors():
    d = tree().to_dict()
    d["nodes"]["q2"]["branches"]["yes"] = "nowhere"
    from arg.tree.schema import parse
    r = check(parse(d))
    assert not r["ok"] and any("nowhere" in e for e in r["errors"])
    d = tree().to_dict()
    d["nodes"]["q3"]["branches"]["401"] = "q1"            # 순환
    r = check(parse(d))
    assert any("순환" in e for e in r["errors"])
    d = tree().to_dict()
    d["nodes"]["orphan"] = {"label": "other"}
    assert any("도달할 수 없다" in e for e in check(parse(d))["errors"])
    d = tree().to_dict()
    d["labels"].append("oom_killed")
    assert any("oom_killed" in e and "리프" in e for e in check(parse(d))["errors"])
    d = tree().to_dict()
    d["nodes"]["leaf_other"]["template"] = "{missing}"
    assert any("missing" in e for e in check(parse(d))["errors"])
    d = tree().to_dict()
    d["nodes"]["q1"]["patterns"] = ["("]
    assert any("정규식" in e for e in check(parse(d))["errors"])
    d = tree().to_dict()
    d["max_depth"] = 2
    assert any("깊이" in e for e in check(parse(d))["errors"])


def test_overlap_and_missing_source_rule_are_warnings_not_errors():
    d = tree().to_dict()
    d["nodes"]["q2"]["branches"]["no"] = "leaf_secret"     # yes -> q3 아래에도 leaf_secret 이 있다
    del d["nodes"]["q1"]["source_rule"]
    from arg.tree.schema import parse
    r = check(parse(d))
    assert any("겹침" in w for w in r["warnings"]) and any("근거 없음" in w for w in r["warnings"])


def test_duplicate_ids_are_rejected():
    with pytest.raises(TreeError):
        loads("version: 1\nlabels: [a]\nroot: x\nnodes:\n  x: {label: a}\n  x: {label: a}\n")


def test_walk_rule_only_then_model_with_quote_validation():
    t = tree()
    assert walk.walk(t, WRAP_LOG)["label"] == "unspecified_failure"
    assert walk.walk(t, OTHER_LOG)["label"] == "other"
    w = walk.walk(t, SECRET_LOG, model_ans("401", "Bad credentials"))
    assert w["label"] == "missing_secret_or_config" and [s["node"] for s in w["path"]] == ["q1", "q2", "q3"]
    w = walk.walk(t, PERM_LOG, model_ans("403", "403   Forbidden"))        # 공백 정규화
    assert w["label"] == "permission_denied"


def test_walk_invalid_model_answer_stops_without_label():
    t = tree()
    w = walk.walk(t, SECRET_LOG, model_ans("401", "this quote is not in the log"))
    assert w["label"] is None and w["status"] == "invalid_answer" and w["stopped_at"] == "q3"
    w = walk.walk(t, SECRET_LOG, model_ans("500", "Bad credentials"))
    assert w["status"] == "invalid_answer"
    w = walk.walk(t, SECRET_LOG, None)
    assert w["status"] == "no_answer" and w["stopped_at"] == "q3"


def test_nearest_relation_and_first_divergence():
    t = tree()
    assert walk.nearest(t, "missing_secret_or_config") == ["permission_denied"]
    assert walk.relation(t, "missing_secret_or_config", "permission_denied") == "close"
    assert walk.relation(t, "missing_secret_or_config", "other") == "disputed"
    assert walk.relation(t, "other", "other") == "same" and walk.relation(t, None, "other") == "unknown"
    a = walk.walk(t, SECRET_LOG, model_ans("401", "Bad credentials"))["path"]
    b = walk.walk(t, SECRET_LOG, model_ans("403", "Bad credentials"))["path"]
    assert walk.first_divergence(a, b) == {"node": "q3", "a": "401", "b": "403"}
    assert walk.first_divergence(a, a) is None
    assert walk.first_divergence(a, a[:1])["node"] == "q2"


def test_branch_usage_counts_answers_and_zero_nodes():
    t = tree()
    paths = [walk.walk(t, WRAP_LOG)["path"], walk.walk(t, OTHER_LOG)["path"]]
    u = walk.branch_usage(t, paths)
    assert u["answers"]["q1"] == {"no": 1, "yes": 1} and u["answers"]["q2"] == {"no": 1}
    assert u["zero_nodes"] == ["q3"]


GOOD = EX.read_text(encoding="utf-8")


def test_draft_generates_and_checks_and_retries_once_with_errors():
    seen = []

    def llm(model, prompt):
        seen.append(prompt)
        return "```yaml\n" + ("broken: [" if len(seen) == 1 else GOOD) + "\n```" if len(seen) == 1 else "```yaml\n" + GOOD + "```"
    out = draft.generate(llm, "solar-pro4", ["unspecified_failure", "missing_secret_or_config", "permission_denied", "other"], "경계 규칙")
    assert out["attempts"] == 2 and out["check"]["ok"] and "읽기 오류" in seen[1]


def test_draft_stops_when_check_keeps_failing():
    bad = "version: 1\nlabels: [a]\nroot: x\nnodes:\n  x: {label: a}\n  y: {label: a}\n"
    with pytest.raises(TreeError):
        draft.generate(lambda m, p: bad, "m", ["a"], "b")


def test_draft_prompt_uses_labels_and_boundaries_and_review_only_reports():
    p = draft.build_draft_prompt(["x", "y"], "규칙 하나", {"x": "정의 x"})
    assert "x, y" in p and "규칙 하나" in p and "정의 x" in p and "source_rule" in p
    items = draft.cross_review(lambda m, pr: '[{"node": "q2", "kind": "overlap", "note": "겹친다"}]', "gpt-6-luna", GOOD, ["a"])
    assert items == [{"node": "q2", "kind": "overlap", "note": "겹친다"}]
    assert draft.parse_review("not json")[0]["kind"] == "unparsed"


def test_extract_builds_path_from_narrative_and_validates_quotes():
    t = tree()
    good = json.dumps({"q2": {"answer": "yes", "quote": "Bad credentials"}, "q3": {"answer": "401", "quote": "Bad credentials"}})
    r = extract.path_from_narrative(t, "서술...", lambda m, p: good, "m", log=SECRET_LOG)
    assert r["label"] == "missing_secret_or_config" and r["status"] == "ok"
    bad = json.dumps({"q3": {"answer": "401", "quote": "invented"}})
    r = extract.path_from_narrative(t, "서술...", lambda m, p: bad, "m", log=SECRET_LOG)
    assert r["status"] == "invalid_answer" and r["label"] is None
    r = extract.path_from_narrative(t, "서술...", lambda m, p: "{}", "m", log=SECRET_LOG)
    assert r["status"] == "no_answer" and r["stopped_at"] == "q3"
    r = extract.path_from_narrative(t, "서술...", lambda m, p: "not json", "m", log=None)
    assert r["status"] == "no_answer" and r["stopped_at"] == "q1"


def test_report_summary_counts_and_split_warning():
    t = tree()
    rows = []
    for i, (log, ans) in enumerate([(WRAP_LOG, None), (OTHER_LOG, None), (SECRET_LOG, None)]):
        w = walk.walk(t, log)
        rows.append({"id": f"c{i}", "label": w["label"], "path": w["path"], "status": w["status"]})
    s = report.summarize(t, rows, split="fix", gold={"c0": "unspecified_failure", "c1": "other", "c2": "missing_secret_or_config"})
    assert s["label_reach"] == {"unspecified_failure": 1, "other": 1, "(없음)": 1}
    assert s["other_ratio"] == pytest.approx(1 / 3) and s["accuracy"] == pytest.approx(2 / 3) and "수정용" in s["warning"]
    assert "permission_denied" in s["unreached_labels"] and "q3" not in s["zero_nodes"]
    assert "other 비율" in report.render(s)
    assert "warning" not in report.summarize(t, rows, split="validation", gold={"c0": "other"})


def test_approval_records_digest_and_detects_change(tmp_path):
    p = tmp_path / "t.yaml"
    p.write_text(GOOD, encoding="utf-8")
    t = load(p)
    assert not ap.status(t, p)["approved"] and "초안" in ap.status(t, p)["warning"]
    rec = ap.approve(p, "홍길동")
    assert rec["tree_digest"] == digest(t) and ap.status(t, p)["approved"]
    p.write_text(GOOD.replace("권한 또는 인증을 거부하는 메시지인가", "다른 질문"), encoding="utf-8")
    st = ap.status(load(p), p)
    assert not st["approved"] and "바뀌었다" in st["warning"]
    with pytest.raises(ValueError):
        ap.approve(p, " ")


def test_cli_check_summary_approve_draft_plan(tmp_path, capsys):
    from arg import cli
    assert cli.main(["tree", "check", str(EX)]) == 0
    out = capsys.readouterr().out
    assert "검증 통과" in out and "승인되지 않은 초안" in out
    cases = tmp_path / "c.jsonl"
    cases.write_text("\n".join(json.dumps({"id": f"c{i}", "evidence": l, "expected_root_cause": e}) for i, (l, e) in
                               enumerate([(WRAP_LOG, "unspecified_failure"), (OTHER_LOG, "other")])), encoding="utf-8")
    assert cli.main(["tree", "summary", str(EX), "--cases", str(cases), "--split", "validation"]) == 0
    assert "other 비율" in capsys.readouterr().out
    t = tmp_path / "t.yaml"
    t.write_text(GOOD, encoding="utf-8")
    assert cli.main(["tree", "approve", str(t), "--by", "tester"]) == 0
    assert cli.main(["tree", "check", str(t)]) == 0 and "승인되지 않은" not in capsys.readouterr().out
    assert cli.main(["tree", "draft", "--out", str(tmp_path / "d.yaml")]) == 0       # --yes 없이는 호출하지 않는다
    assert "--yes" in capsys.readouterr().out and not (tmp_path / "d.yaml").exists()
    bad = tmp_path / "bad.yaml"
    bad.write_text(GOOD.replace("branches: {yes: q2, no: leaf_unspecified}", "branches: {yes: q2, no: gone}"), encoding="utf-8")
    assert cli.main(["tree", "check", str(bad)]) == 1
    assert cli.main(["tree", "approve", str(bad), "--by", "x"]) == 1
