import json, pathlib
from arg import compare as cp

FX = pathlib.Path(__file__).parent / "fixtures"
L = lambda n: json.loads((FX / n).read_text(encoding="utf-8"))


def row(res, name):
    return next(r for r in res["comparison"]["delta"] if r["name"] == name)


def test_terse_to_full_is_regression_with_cost_up():
    res = cp.compare(L("base.json"), L("head.json"))
    c = row(res, "correctness")
    assert round(c["base"], 3) == 0.931 and round(c["head"], 3) == 0.764
    assert c["change"] < -16 and c["within_noise"] is False
    assert any("정확도" in a and "하락" in a for a in res["comparison"]["advisory"])
    assert res["comparison"]["report_mode"] == "report_only"


def test_terse_to_2b_cost_up_accuracy_within_noise_is_unclear_benefit():
    res = cp.compare(L("base.json"), L("full2b.json"))
    assert row(res, "correctness")["within_noise"] is True
    assert any("이득이 불분명" in a for a in res["comparison"]["advisory"])


def test_unpriced_cost_is_null_not_zero():
    res = cp.compare(L("base.json"), L("unpriced_head.json"))
    assert row(res, "cost")["head"] is None and row(res, "cost")["change"] is None
    assert any("비용 미측정" in a for a in res["comparison"]["advisory"])
    md = cp.markdown(L("base.json"), L("unpriced_head.json"), res["comparison"], res["cases_diff"])
    assert "가격 미등록" in md


def test_cases_diff_puts_changed_cases_first():
    res = cp.compare(L("base.json"), L("head.json"))
    d = res["cases_diff"]
    assert d[0]["changed"] and d[0]["direction"] == "worse"
    flags = [x["changed"] for x in d]
    assert flags == sorted(flags, reverse=True)


def _with_trace_latency(doc, mean, std):
    d = json.loads(json.dumps(doc))
    d["summary"]["metrics"].append({"name": "latency_trace", "mean": mean, "stddev": std, "n": 72, "unit": "ms",
                                    "direction": "lower_is_better", "source": "langfuse_trace"})
    return d


def test_latency_trace_row_appears_only_when_measured():
    # 없으면(Langfuse 없이 실행) 줄을 만들지 않는다
    res = cp.compare(L("base.json"), L("head.json"))
    assert all(r["name"] != "latency_trace" for r in res["comparison"]["delta"])
    # 둘 다 있으면 지연 계열로 비교한다(낮을수록 좋음)
    res = cp.compare(_with_trace_latency(L("base.json"), 1000.0, 20.0), _with_trace_latency(L("head.json"), 800.0, 20.0))
    r = row(res, "latency_trace")
    assert r["change"] < -15 and r["within_noise"] is False
    assert cp.fmt("latency_trace", 800.0) == "800ms"


def test_compare_works_when_neither_run_has_a_judge_score():
    """--judge none 으로 돌린 실행끼리(Evidence 판정 지표 없음)도 비교·판정 입력이 만들어져야 한다(#136)."""
    import copy, json, pathlib
    fx = pathlib.Path(__file__).resolve().parents[1] / "ci" / "fixtures"
    b = json.loads((fx / "base.json").read_text(encoding="utf-8"))
    h = json.loads((fx / "head.json").read_text(encoding="utf-8"))
    for d in (b, h):
        d["summary"]["metrics"] = [m for m in d["summary"]["metrics"] if m["name"] != "evidence"]
    out = cp.compare(b, h)
    names = [r["name"] for r in out["comparison"]["delta"]]
    assert "evidence" not in names and "correctness" in names
    assert not any("근거(evidence)" in a for a in out["comparison"]["advisory"])


def _with_prompt(doc, name, digest):
    d = json.loads(json.dumps(doc))
    d["run"]["agent"]["prompt_id"] = name
    if digest is None:
        d["run"]["agent"].pop("prompt_digest", None)
    else:
        d["run"]["agent"]["prompt_digest"] = digest
    return d


def _adv(b, h):
    return cp.compare(b, h)["comparison"]["advisory"]


def test_prompt_digest_notes_do_not_block_comparison():
    b, h = L("base.json"), L("head.json")
    same_name_changed = _adv(_with_prompt(b, "p", "aaaa"), _with_prompt(h, "p", "bbbb"))
    assert any("이름이 같지만 내용이 바뀌었다" in a for a in same_name_changed)
    assert cp.compare(_with_prompt(b, "p", "aaaa"), _with_prompt(h, "p", "bbbb"))["comparison"]["comparability"]["comparable"]    # 막지 않는다
    assert any("내용은 같다" in a for a in _adv(_with_prompt(b, "p1", "aaaa"), _with_prompt(h, "p2", "aaaa")))
    assert not any("프롬프트" in a and "해시" in a for a in _adv(_with_prompt(b, "p1", "aaaa"), _with_prompt(h, "p2", "bbbb")))      # 이름도 내용도 다르면 정상 비교
    assert any("한쪽 결과에만" in a for a in _adv(_with_prompt(b, "p", None), _with_prompt(h, "p", "bbbb")))
    assert not any("해시" in a for a in _adv(_with_prompt(b, "p", None), _with_prompt(h, "p", None)))                              # 예전 결과끼리는 조용히


def test_runner_prompt_digest_ignores_line_endings():
    from arg import runner
    assert runner.prompt_digest("a\r\nb") == runner.prompt_digest("a\nb") and runner.prompt_digest("a") != runner.prompt_digest("b")
    assert len(runner.prompt_digest("x")) == 16
