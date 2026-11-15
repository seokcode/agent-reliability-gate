"""웹 정답 생성기: 시드 재현성, 변형, 정답표, 루프백 바인딩, 앱이 정답표대로 동작하는지(점검 도구 없이 직접 요청)."""
import http.client

import pytest

from arg.gen import weblab as wl


def test_same_seed_same_spec_and_different_seed_differs():
    a, b = wl.generate(7, "mixed"), wl.generate(7, "mixed")
    assert a.to_dict() == b.to_dict()
    assert any(wl.generate(s, "mixed").to_dict() != a.to_dict() for s in range(8, 20))


def test_variants():
    assert all(wl.generate(1, "vulnerable").planted.values())
    assert not any(wl.generate(1, "secure").planted.values())
    for s in range(30):
        v = list(wl.generate(s, "mixed").planted.values())
        assert any(v) and not all(v)
    assert wl.generate(1, plant=["open_admin"]).planted["open_admin"] and sum(wl.generate(1, plant=["open_admin"]).planted.values()) == 1
    with pytest.raises(wl.WebLabError):
        wl.generate(1, "nope")
    with pytest.raises(wl.WebLabError):
        wl.generate(1, plant=["x"])


def test_paths_do_not_depend_on_variant():
    assert wl.generate(5, "vulnerable").probe_args() == wl.generate(5, "secure").probe_args()


def test_answer_table_lists_every_vuln_with_owasp_tool_rule():
    t = wl.generate(3, "mixed").answer_table()
    assert [r["id"] for r in t] == list(wl.VULNS) and all(r["owasp"].startswith("A") and r["tool"] and r["rule"] for r in t)


def test_app_binds_loopback_only():
    with wl.PracticeApp(wl.generate(1, "secure")) as app:
        assert app._srv.server_address[0] == "127.0.0.1" and app.url.startswith("http://127.0.0.1:")


def _get(app, path, method="GET", body=None):
    c = http.client.HTTPConnection("127.0.0.1", app._srv.server_port, timeout=5)
    c.request(method, path, body=body, headers={"Content-Type": "application/x-www-form-urlencoded"} if body else {})
    r = c.getresponse()
    out = r.status, dict((k.lower(), v) for k, v in r.getheaders()), r.read().decode()
    c.close()
    return out


def test_vulnerable_app_behaves_as_planted():
    s = wl.generate(2, "vulnerable")
    with wl.PracticeApp(s) as app:
        st, h, body = _get(app, "/")
        assert "content-security-policy" not in h and "integrity" not in body
        assert _get(app, s.admin_path)[0] == 200
        assert "<arg>" in _get(app, f"{s.reflect_path}?{s.reflect_param}=<arg>")[2]
        assert _get(app, "/?x=%27")[0] == 500 and "Traceback" in _get(app, "/?x=%27")[2]
        assert [_get(app, s.login_path, "POST", "username=a&password=b")[0] for _ in range(6)] == [401] * 6


def test_secure_app_behaves_safely():
    s = wl.generate(2, "secure")
    with wl.PracticeApp(s) as app:
        st, h, body = _get(app, "/")
        assert "content-security-policy" in h and "integrity=" in body
        assert _get(app, s.admin_path)[0] == 401
        assert "&lt;arg&gt;" in _get(app, f"{s.reflect_path}?{s.reflect_param}=<arg>")[2]
        assert _get(app, "/?x=%27")[0] == 400
        codes = [_get(app, s.login_path, "POST", "username=a&password=b")[0] for _ in range(6)]
        assert codes[:3] == [401] * 3 and codes[3:] == [429] * 3
