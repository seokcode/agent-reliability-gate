"""`arg refs`(기준 답 명령)와 jev 판정기. 모델 호출 없음: 입력은 `arg run` 결과 JSON 모양의 가짜 파일이다."""
import json
import pathlib

import pytest

from arg import cli
from arg import judges_jev as jev
from arg import refs_cmd

TREE = pathlib.Path(__file__).resolve().parents[1] / "trees" / "example-ci-failure.yaml"


def result(preds: dict, evidence: dict | None = None, repeats=1):
    cases = []
    for cid, label in preds.items():
        for r in range(1, repeats + 1):
            lab = label[r - 1] if isinstance(label, list) else label
            ms = [{"name": "evidence", "value": (evidence or {}).get(cid)}] if evidence and cid in evidence else []
            cases.append({"case_id": cid, "repeat_index": r, "prediction": lab, "metrics": ms})
    return {"cases": cases}


def write(p, obj):
    pathlib.Path(p).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return str(p)


def test_predictions_use_majority_label_and_mean_evidence():
    d = result({"a": ["x", "y", "x"], "b": [None, None, None]}, {"a": 0.5}, repeats=3)
    p = refs_cmd.predictions(d)
    assert p["a"]["label"] == "x" and p["a"]["evidence_score"] == 0.5 and p["b"]["label"] is None and p["b"]["format_error"]


def test_build_applies_user_labels_cross_and_pending(tmp_path, capsys):
    cases = tmp_path / "cases.jsonl"
    rows = [{"id": "u", "evidence": "log u"}, {"id": "ok", "evidence": "log ok"}, {"id": "hr", "evidence": "log hr"}, {"id": "far", "evidence": "log far"}]
    cases.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    main = write(tmp_path / "main.json", result({"u": "other", "ok": "unspecified_failure", "hr": "missing_secret_or_config", "far": "missing_secret_or_config"}))
    cross = write(tmp_path / "cross.json", result({"hr": "permission_denied", "far": "other"}))
    users = write(tmp_path / "users.json", {"u": "permission_denied"})
    out = tmp_path / "refs.json"
    assert cli.main(["refs", "build", "--cases", str(cases), "--main", main, "--cross", cross, "--tree", str(TREE), "--user-labels", users, "--out", str(out)]) == 0
    refs = {r["case_id"]: r for r in json.loads(out.read_text(encoding="utf-8"))}
    assert refs["u"]["source"] == "user_label" and refs["u"]["status"] == "human" and refs["u"]["label"] == "permission_denied"
    assert refs["hr"]["status"] == "close" and refs["far"]["status"] == "disputed"
    assert refs["ok"]["label"] == "unspecified_failure" and refs["ok"]["status"] in ("exact", "pending")
    assert refs["hr"]["tree_digest"] and refs["hr"]["nearest"] == ["permission_denied"]
    assert "기준 답 4건" in capsys.readouterr().out


def make_refs(tmp_path):
    refs = [
        {"case_id": "a", "log_digest": "da", "label": "x", "status": "exact", "source": "model", "nearest": []},
        {"case_id": "b", "log_digest": "db", "label": "x", "status": "disputed", "source": "model", "nearest": []},
        {"case_id": "c", "log_digest": "dc", "label": "x", "status": "close", "source": "model", "nearest": ["y"]},
        {"case_id": "d", "log_digest": "dd", "label": None, "status": "pending", "source": "model", "nearest": []},
    ]
    return write(tmp_path / "refs.json", refs), refs


def test_score_and_queue_and_apply(tmp_path, capsys):
    refs_path, _ = make_refs(tmp_path)
    base = write(tmp_path / "base.json", result({"a": "x", "b": "x", "c": "x", "d": "x"}))
    head = write(tmp_path / "head.json", result({"a": "x", "b": "y", "c": "y", "d": "y"}))
    assert cli.main(["refs", "score", "--refs", refs_path, "--run", head, "--json"]) == 0
    s = json.loads(capsys.readouterr().out)
    assert s["n"] == 3 and s["excluded"] == 1 and s["strict"] == pytest.approx(1 / 3) and s["lenient"] == pytest.approx(2 / 3)
    out = tmp_path / "q.json"
    assert cli.main(["refs", "queue", "--refs", refs_path, "--base", base, "--head", head, "--cap", "1", "--out", str(out)]) == 0
    q = json.loads(out.read_text(encoding="utf-8"))
    assert [x["case_id"] for x in q["questions"]["ask"]] == ["b"] and [x["case_id"] for x in q["questions"]["deferred"]] == ["c", "d"] or \
        [x["case_id"] for x in q["questions"]["ask"]] == ["b"]
    assert q["questions"]["skipped_no_impact"] == [] and q["range"]["undecided_with_impact"] == 3 and q["sample"]["priority"] is not None
    text = capsys.readouterr().out
    assert "질문 1건(상한 1)" in text
    ans = write(tmp_path / "ans.json", {"b": "y"})
    assert cli.main(["refs", "apply", "--refs", refs_path, "--answers", ans]) == 0
    refs = {r["case_id"]: r for r in json.loads(pathlib.Path(refs_path).read_text(encoding="utf-8"))}
    assert refs["b"]["status"] == "human" and refs["b"]["source"] == "human_review" and refs["b"]["label"] == "y"


def test_queue_skips_asking_when_range_is_decided(tmp_path, capsys):
    refs = [{"case_id": f"k{i}", "log_digest": f"d{i}", "label": "x", "status": "exact", "source": "model", "nearest": []} for i in range(98)]
    refs.append({"case_id": "p", "log_digest": "dp", "label": "x", "status": "disputed", "source": "model", "nearest": []})
    rp = write(tmp_path / "refs.json", refs)
    preds_b = {f"k{i}": "x" for i in range(98)} | {"p": "x"}
    preds_h = {f"k{i}": "x" for i in range(98)} | {"p": "y"}
    assert cli.main(["refs", "queue", "--refs", rp, "--base", write(tmp_path / "b.json", result(preds_b)),
                     "--head", write(tmp_path / "h.json", result(preds_h)), "--max-drop-pp", "3"]) == 0
    out = capsys.readouterr().out
    assert "질문 0건" in out and "질문하지 않음" in out


def test_queue_reuses_stored_human_answers(tmp_path, capsys):
    refs_path, _ = make_refs(tmp_path)
    store = tmp_path / "human.json"
    store.write_text(json.dumps({"db|": {"answer": "y", "by": "kim", "at": ""}}), encoding="utf-8")
    base = write(tmp_path / "base.json", result({"a": "x", "b": "x", "c": "x", "d": "x"}))
    head = write(tmp_path / "head.json", result({"a": "x", "b": "y", "c": "x", "d": "x"}))
    assert cli.main(["refs", "queue", "--refs", refs_path, "--base", base, "--head", head, "--store", str(store)]) == 0
    assert "재사용 1건" in capsys.readouterr().out


# ---------------------------------------------------------------- jev
def provider(probs):
    return lambda q, choices: probs


def test_jev_not_configured_stops_and_never_substitutes():
    with pytest.raises(jev.JevNotConfigured):
        jev.choose("q", ["a", "b"], None)


def test_jev_adoption_threshold_top3_and_normalization():
    r = jev.choose("q", ["a", "b", "c", "d"], provider({"a": 6, "b": 3, "c": 1}), min_prob=0.5)
    assert r["label"] == "a" and r["prob"] == pytest.approx(0.6) and r["adopted"] and not r["escalate"] and r["top3"] == ["a", "b", "c"]
    r = jev.choose("q", ["a", "b"], provider({"a": 0.4, "b": 0.35}), min_prob=0.6)
    assert r["prob"] == pytest.approx(0.4 / 0.75) and r["escalate"] and not r["adopted"]
    assert jev.choose("q", ["a", "b"], provider({"a": 0.2, "b": 0.8}))["adopted"]            # 기준이 없으면 기록만
    with pytest.raises(ValueError):
        jev.choose("q", ["a", "b"], provider({"z": 1.0}))
    with pytest.raises(ValueError):
        jev.choose("q", ["a"], provider({"a": 1.0}))
    with pytest.raises(ValueError):
        jev.choose("q", ["a", "b"], provider({}))


def test_jev_calibration_bins():
    rows = [(0.95, True), (0.9, True), (0.85, False), (0.5, False), (1.0, True)]
    cal = jev.calibration(rows, bins=5)
    assert cal[4]["n"] == 4 and cal[4]["accuracy"] == pytest.approx(0.75) and cal[2]["n"] == 1 and cal[0]["accuracy"] is None
