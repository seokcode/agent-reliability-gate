"""모델 사전 검증(arg/preflight.py): 5가지 결과와 멈춤 동작, 재사용 시간 제한. 실제 게이트웨이를 부르지 않는다."""
import pytest

from arg import preflight as pf

URL = "http://gw.test"


def listing_ok(url, key, models):
    return {"reachable": True, "models_listed": 5, "missing_models": [], "errors": []}


def call_with(resp_model, **extra):
    calls = []

    def call(model, prompt, temperature=0.0, max_tokens=16):
        calls.append(model)
        return {"text": "pong", "response_model": resp_model, **extra}
    call.calls = calls
    return call


def v(model="solar-pro4", role="main", **kw):
    kw.setdefault("key", "secret-not-printed")
    kw.setdefault("url", URL)
    kw.setdefault("listing", listing_ok)
    kw.setdefault("use_cache", False)
    return pf.verify_model(role, model, **kw)


@pytest.mark.parametrize("requested,resp,want", [
    ("solar-pro4", "solar-pro4", "alias_only"),
    ("solar-pro4", None, "alias_only"),
    ("solar-pro4", "solar-pro4-260806", "match"),
    ("gpt-6-luna", "openai/gpt-6-luna-2026-01-02", "match"),
    ("gpt-6-luna", "gpt-4.1-mini", "mismatch"),
    ("solar-pro4", "solar-pro4x", "mismatch"),
    ("solar-pro4", "solar-mini4-260922", "mismatch"),
])
def test_classify_identity(requested, resp, want):
    assert pf.classify_identity(requested, resp) == want


def test_match_and_alias_only_proceed_with_warning_for_alias():
    assert v(call=call_with("solar-pro4-260806"))["status"] == "match"
    r = v(call=call_with("solar-pro4"))
    assert r["status"] == "alias_only" and "경고" in r["warning"]


def test_mismatch_stops_and_shows_both_names():
    r = v("gpt-6-luna", role="cross", call=call_with("gpt-4.1-mini"))
    assert r["status"] == "mismatch" and "gpt-6-luna" in r["reason"] and "gpt-4.1-mini" in r["reason"]


def test_unavailable_without_key_or_gateway_and_no_call_is_sent():
    c = call_with("solar-pro4")
    assert v(key="", call=c)["status"] == "unavailable"
    assert v(url="", call=c)["status"] == "unavailable"
    assert c.calls == []


def test_unavailable_when_model_not_listed_or_unreachable_or_no_listing():
    c = call_with("solar-pro4")
    miss = lambda u, k, m: {"reachable": True, "models_listed": 3, "missing_models": m, "errors": []}
    assert "목록에" in v(call=c, listing=miss)["reason"]
    down = lambda u, k, m: {"reachable": False, "models_listed": None, "missing_models": [], "errors": ["연결 실패: URLError"]}
    assert v(call=c, listing=down)["status"] == "unavailable"
    noauth = lambda u, k, m: {"reachable": True, "models_listed": None, "missing_models": [], "errors": ["모델 목록 조회 401"]}
    assert v(call=c, listing=noauth)["status"] == "unavailable"
    assert c.calls == []


def test_test_call_failure_is_unavailable_without_leaking_key():
    def boom(*a, **k):
        raise RuntimeError("HTTP 401 invalid key")
    r = v(call=boom)
    assert r["status"] == "unavailable" and "secret-not-printed" not in str(r)


def test_off_model_is_not_verified():
    c = call_with("x")
    assert v("none", call=c)["status"] == "match" and c.calls == []


def test_roles_stop_report_and_ensure_raises_before_any_request():
    c = call_with("gpt-4.1-mini")
    with pytest.raises(pf.PreflightError) as ei:
        pf.ensure({"judge": "gpt-6-luna"}, key="k", url=URL, listing=listing_ok, call=c, use_cache=False)
    assert "gpt-6-luna" in str(ei.value) and ei.value.report["stopped"][0]["status"] == "mismatch"


def test_ok_report_collects_alias_warnings():
    rep = pf.ensure({"agent": "solar-mini4", "judge": "solar-pro4"}, key="k", url=URL, listing=listing_ok,
                    call=call_with(None), use_cache=False)
    assert rep["ok"] and len(rep["warnings"]) == 2


def test_cache_reuses_within_ttl_and_reverifies_after(monkeypatch):
    monkeypatch.setenv("ARG_PREFLIGHT_TTL_S", "100")
    c, t = call_with("solar-pro4-260806"), [1000.0]
    args = dict(key="k", url=URL, listing=listing_ok, call=c, now=lambda: t[0])
    pf.verify_model("main", "solar-pro4", **args)
    pf.verify_model("main", "solar-pro4", **args)
    assert len(c.calls) == 1
    t[0] += 101
    pf.verify_model("main", "solar-pro4", **args)
    assert len(c.calls) == 2
    pf.verify_model("main", "solar-pro4", **{**args, "url": "http://other.test"})   # 게이트웨이 주소가 바뀌면 다시 검증
    assert len(c.calls) == 3


def test_stop_results_are_not_cached():
    c = call_with("gpt-4.1-mini")
    args = dict(key="k", url=URL, listing=listing_ok, call=c)
    pf.verify_model("cross", "gpt-6-luna", **args)
    pf.verify_model("cross", "gpt-6-luna", **args)
    assert len(c.calls) == 2


def test_enabled_flag(monkeypatch):
    monkeypatch.setenv("ARG_PREFLIGHT", "off")
    assert not pf.enabled()
    monkeypatch.setenv("ARG_PREFLIGHT", "on")
    assert pf.enabled()
