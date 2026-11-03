"""모델·프롬프트 교체 비교표(arg matrix, #144): 기준 대비 변화, 비교 불가 표시, 모름 처리, 오류. 모델 호출 없음."""
import copy
import json
import pathlib

import pytest

from arg import matrix as mx

FX = pathlib.Path(__file__).resolve().parents[1] / "ci" / "fixtures"


def doc(model="m-a", prompt="p", corr=0.9, std=0.0, digest=None, cost="keep", run_id=None, repeats=None, tokens=None):
    d = json.loads((FX / "base.json").read_text(encoding="utf-8"))
    d = copy.deepcopy(d)
    d["run"]["agent"]["model"], d["run"]["agent"]["prompt_id"] = model, prompt
    d["run"]["run_id"] = run_id or f"{model}-{prompt}"
    if digest:
        d["run"]["dataset"]["digest"] = digest
    if repeats:
        d["run"]["repeats"] = repeats
    for m in d["summary"]["metrics"]:
        if m["name"] == "correctness":
            m["mean"], m["stddev"] = corr, std
        if m["name"] == "tokens" and tokens is not None:
            m["mean"] = tokens
        if m["name"] == "cost" and cost is None:
            m["mean"] = None
    if tokens is not None and not any(m["name"] == "tokens" for m in d["summary"]["metrics"]):    # 예전 fixture 에는 tokens 지표가 없다
        d["summary"]["metrics"].append({"name": "tokens", "mean": tokens, "stddev": 0.0, "n": 1, "unit": "count",
                                        "direction": "lower_is_better", "source": "gateway"})
    return d


def test_baseline_and_changes_with_noise_floor():
    res = mx.build([doc("a", corr=0.80), doc("b", corr=0.90), doc("c", corr=0.805)])
    base, better, same = res["rows"]
    assert base["is_baseline"] and base["delta"] is None
    assert better["delta"]["change_pp"] == pytest.approx(10.0) and better["delta"]["within_noise"] is False
    assert same["delta"]["within_noise"] is True                       # 케이스 1건 분량보다 작은 변화는 흔들림 범위


def test_baseline_can_be_chosen_and_validated():
    docs = [doc("a", corr=0.5), doc("b", corr=0.9)]
    res = mx.build(docs, baseline=1)
    assert res["baseline"] == docs[1]["run"]["run_id"]
    assert res["rows"][0]["delta"]["change_pp"] == pytest.approx(-40.0)
    with pytest.raises(mx.MatrixError, match="범위"):
        mx.build(docs, baseline=5)
    with pytest.raises(mx.MatrixError, match="2개 이상"):
        mx.build(docs[:1])


def test_different_dataset_is_marked_not_comparable_and_has_no_delta():
    res = mx.build([doc("a"), doc("b", digest="deadbeefdeadbeef")])
    r = res["rows"][1]
    assert r["comparable"] is False and r["delta"] is None
    assert any("데이터셋이 달라" in n for n in res["notes"])
    assert "비교 불가" in mx.markdown(res)


def test_unknown_cost_is_shown_as_unknown_not_zero():
    res = mx.build([doc("a", cost=None), doc("b", cost=None)])
    md = mx.markdown(res)
    assert "모름" in md and "$0" not in md
    assert any("비용을 모르는" in n for n in res["notes"])


def test_weak_baseline_and_mixed_repeats_are_called_out():
    res = mx.build([doc("a", corr=0.5, repeats=1), doc("b", corr=0.9, repeats=3)])
    notes = " ".join(res["notes"])
    assert "기준 정확도가 50%" in notes and "반복 횟수가 실행마다 다르다" in notes


def test_token_change_is_reported_relative_to_baseline():
    res = mx.build([doc("a", tokens=100.0), doc("b", tokens=150.0)])
    assert res["rows"][1]["tokens_change_pct"] == pytest.approx(50.0)
    assert "(+50%)" in mx.markdown(res)


def test_markdown_marks_improvement_regression_and_noise():
    md = mx.markdown(mx.build([doc("a", corr=0.8), doc("b", corr=0.95), doc("c", corr=0.6), doc("d", corr=0.805)]))
    assert "▲ 개선" in md and "▼ 악화" in md and "흔들림 범위" in md and "기준" in md


def test_load_rejects_unreadable_or_non_arg_files(tmp_path):
    p = tmp_path / "x.json"
    p.write_text(json.dumps({"hello": 1}), encoding="utf-8")
    with pytest.raises(mx.MatrixError, match="ARG 결과 파일이 아니다"):
        mx.load([p])
    with pytest.raises(mx.MatrixError, match="읽을 수 없다"):
        mx.load([tmp_path / "missing.json"])
    ok = tmp_path / "ok.json"
    ok.write_text(json.dumps(doc("a")), encoding="utf-8")
    assert mx.load([ok])[0]["_path"] == str(ok)
