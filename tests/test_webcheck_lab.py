"""web-check 확장(본문·이상 입력 요청): 정답 생성기가 만든 연습 앱으로 재현율·오탐을 정답표와 대조한다. 외부 네트워크 없음(루프백)."""
import pytest

import arg
from arg import webcheck as wc
from arg.gen import weblab as wl

PY_SEEDS = range(12)


def test_arg_comes_from_this_checkout():
    assert wl.__file__.startswith(str(__import__("pathlib").Path(arg.__file__).parent))


def _check(app, **kw):
    return wc.evaluate(wc.fetch(app.url, allow_private=True, **kw))


@pytest.mark.parametrize("variant", ["vulnerable", "secure", "mixed"])
def test_webcheck_matches_answer_table_per_variant(variant):
    for seed in PY_SEEDS:
        spec = wl.generate(seed, variant)
        with wl.PracticeApp(spec) as app:
            res = _check(app)
        s = wl.score_detection(spec, res["findings"], ("web-check",))
        assert s["fn"] == 0 and s["fp"] == 0, (seed, variant, s["per_vuln"], res["findings"])


def test_aggregate_recall_and_false_positives_over_seeds():
    tp = fn = fp = tn = 0
    for seed in range(30):
        spec = wl.generate(seed, "mixed")
        with wl.PracticeApp(spec) as app:
            s = wl.score_detection(spec, _check(app)["findings"], ("web-check",))
        tp, fn, fp, tn = tp + s["tp"], fn + s["fn"], fp + s["fp"], tn + s["tn"]
    print(f"web-check 30 시드(mixed): TP={tp} FN={fn} FP={fp} TN={tn} recall={tp/(tp+fn):.2f}")
    assert fn == 0 and fp == 0 and tp > 0 and tn > 0


def test_request_count_is_at_most_two_and_no_probe_means_one():
    spec = wl.generate(1, "secure")
    with wl.PracticeApp(spec) as app:
        r = wc.fetch(app.url, allow_private=True)
        assert r["requests"] == 2 and len(app.requests) == 2
        assert "arg_probe" in app.requests[1][1]
    with wl.PracticeApp(spec) as app:
        r = wc.fetch(app.url, allow_private=True, probe=False)
        assert r["requests"] == 1 and len(app.requests) == 1 and r["probe"] is None


def test_body_is_capped(monkeypatch):
    monkeypatch.setattr(wc, "MAX_BODY", 50)
    with wl.PracticeApp(wl.generate(1, "secure")) as app:
        r = wc.fetch(app.url, allow_private=True, probe=False)
    assert r["body_truncated"] is True and len(r["body"]) <= 50


def test_private_still_blocked_by_default():
    with wl.PracticeApp(wl.generate(1, "secure")) as app:
        with pytest.raises(wc.WebCheckError, match="사설"):
            wc.fetch(app.url)
        assert app.requests == []                       # 차단이면 요청이 나가지 않는다


def test_stack_trace_patterns_and_5xx_without_leak_is_info():
    warn = wc._probe_findings({"status": 500, "body": "Exception in thread main\n  at com.x.Y(Y.java:12)"})
    assert warn[0]["severity"] == "warn"
    info = wc._probe_findings({"status": 503, "body": "Service Unavailable"})
    assert info[0]["severity"] == "info"
    assert wc._probe_findings({"status": 400, "body": "bad request"}) == []


def _resp(body, https=False, final="http://example.test/"):
    return {"url": final, "final_url": final, "status": 200, "https": https, "headers": {}, "redirects": [], "tls_verified": True, "body": body, "probe": None}


def test_sri_rules():
    ext = '<script src="https://cdn.example.org/a.js"></script>'
    assert any(f["rule"] == "web_sri_missing" for f in wc.evaluate(_resp(ext))["findings"])
    ok = '<script src="https://cdn.example.org/a.js" integrity="sha384-x" crossorigin></script>'
    assert not any(f["rule"] == "web_sri_missing" for f in wc.evaluate(_resp(ok))["findings"])
    same = '<script src="/static/a.js"></script><script src="http://example.test/b.js"></script>'
    assert not any(f["rule"] == "web_sri_missing" for f in wc.evaluate(_resp(same))["findings"])     # 같은 출처는 대상 아님
    css = '<link rel="stylesheet" href="//cdn.example.org/a.css"><link rel="icon" href="https://x.example/i.png">'
    f = [x for x in wc.evaluate(_resp(css))["findings"] if x["rule"] == "web_sri_missing"]
    assert f and "1개" in f[0]["message"]                  # 아이콘 link 는 세지 않는다


def test_a04_partial_mixed_content_and_password_over_http():
    mixed = wc.evaluate(_resp('<script src="http://cdn.example.org/a.js"></script>', https=True, final="https://example.test/"))
    assert any(f["rule"] == "web_mixed_content" for f in mixed["findings"])
    pw = '<input type="password" name="p">'
    assert any(f["rule"] == "web_password_over_http" for f in wc.evaluate(_resp(pw))["findings"])
    assert not any(f["rule"] == "web_password_over_http" for f in wc.evaluate(_resp(pw, final="http://127.0.0.1:8000/"))["findings"])    # 로컬 개발은 제외
    assert not any(f["rule"] == "web_password_over_http" for f in wc.evaluate(_resp(pw, https=True, final="https://example.test/"))["findings"])


def test_cli_no_probe_flag(tmp_path):
    from arg.cli import main
    with wl.PracticeApp(wl.generate(1, "secure")) as app:
        assert main(["web-check", app.url, "--allow-private", "--no-probe"]) == 0
        assert len(app.requests) == 1
