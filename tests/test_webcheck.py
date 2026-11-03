"""배포 URL 헤더 점검(#154): 로컬 가짜 서버로 요청·판정, 사설 주소 차단, 리디렉션, 쿠키·버전 노출. 외부 네트워크 없음."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from arg import webcheck as wc
from arg.cli import main

GOOD = {"Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
        "Permissions-Policy": "geolocation=()", "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin",
        "Cross-Origin-Embedder-Policy": "require-corp"}


@pytest.fixture
def server():
    state = {"headers": {}, "cookies": [], "redirect": None}

    class H(BaseHTTPRequestHandler):
        server_version = "t"
        sys_version = ""
        def do_GET(self):
            if state["redirect"] and self.path == "/":
                self.send_response(302); self.send_header("Location", state["redirect"]); self.end_headers(); return
            self.send_response(200); self._headers_buffer = [b for b in self._headers_buffer if not b.lower().startswith(b"server:")]
            for k, v in state["headers"].items():
                self.send_header(k, v)
            for c in state["cookies"]:
                self.send_header("Set-Cookie", c)
            self.end_headers(); self.wfile.write(b"ok")

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{srv.server_port}/"
    yield state
    srv.shutdown()


def run(state, **kw):
    return wc.evaluate(wc.fetch(state["url"], allow_private=True, **kw))


def msgs(res):
    return [f["message"] for f in res["findings"]]


def test_private_addresses_are_blocked_by_default(server):
    with pytest.raises(wc.WebCheckError, match="사설"):
        wc.fetch(server["url"])


def test_only_http_and_https_are_accepted():
    with pytest.raises(wc.WebCheckError, match="http/https"):
        wc.fetch("file:///etc/passwd", allow_private=True)


def test_missing_headers_warn_and_good_headers_have_no_warning(server):
    res = run(server)
    assert res["decision"] == "warn" and any("Content-Security-Policy 없음" in m for m in msgs(res)) and any("HTTPS 가 아닌" in m for m in msgs(res))
    server["headers"] = GOOD
    server["redirect"] = None
    res = run(server)
    assert not [f for f in res["findings"] if f["rule"] in ("web_headers_core", "web_headers_extra")]
    assert [f["rule"] for f in res["findings"]] == ["web_https"]            # http 응답이라 이것만 남는다


def test_frame_protection_accepts_csp_or_xfo(server):
    server["headers"] = {**GOOD, "Content-Security-Policy": "default-src 'self'"}
    assert any("프레임 삽입" in m for m in msgs(run(server)))
    server["headers"] = {**GOOD, "Content-Security-Policy": "default-src 'self'", "X-Frame-Options": "DENY"}
    assert not any("프레임 삽입" in m for m in msgs(run(server)))


def test_nosniff_value_and_leaks_and_deprecated(server):
    server["headers"] = {**GOOD, "X-Content-Type-Options": "sniff", "Server": "nginx/1.18.0", "X-XSS-Protection": "1"}
    m = msgs(run(server))
    assert any("nosniff 가 아니다" in x for x in m) and any("server 헤더가 버전" in x for x in m) and any("X-XSS-Protection" in x for x in m)
    server["headers"] = {**GOOD, "Server": "nginx"}
    assert not any("버전" in x for x in msgs(run(server)))               # 버전 없는 Server 는 지적하지 않는다


def test_cookie_flags(server):
    server["headers"] = GOOD
    server["cookies"] = ["sid=1; Path=/", "ok=1; HttpOnly; SameSite=Lax"]
    m = [x for x in msgs(run(server)) if "쿠키" in x]
    assert len(m) == 1 and "sid" in m[0] and "HttpOnly" in m[0] and "SameSite" in m[0]


def test_redirect_is_followed_and_recorded(server):
    server["headers"] = GOOD
    server["redirect"] = server["url"] + "next"
    res = run(server)
    assert res["redirects"] and res["final_url"].endswith("/next") and res["status"] == 200


def test_hsts_rules_apply_only_to_https_responses():
    base = {"url": "u", "final_url": "u", "status": 200, "redirects": [], "tls_verified": True}
    https = wc.evaluate({**base, "https": True, "headers": {}})
    assert any(f["rule"] == "web_headers_hsts" and f["severity"] == "warn" for f in https["findings"])
    weak = wc.evaluate({**base, "https": True, "headers": {"strict-transport-security": ["max-age=100"]}})
    assert any("max-age 100" in f["message"] for f in weak["findings"])
    noage = wc.evaluate({**base, "https": True, "headers": {"strict-transport-security": ["includeSubDomains"]}})
    assert any("max-age 가 없다" in f["message"] for f in noage["findings"])
    http = wc.evaluate({**base, "https": False, "headers": {}})
    assert not any(f["rule"] == "web_headers_hsts" for f in http["findings"])


def test_markdown_states_limits(server):
    assert "적정성" in wc.markdown(run(server))


def test_cli_exit_codes_and_outputs(server, tmp_path):
    out = tmp_path / "w.json"
    assert main(["web-check", server["url"], "--allow-private", "--out", str(out), "--md", str(tmp_path / "w.md")]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["decision"] == "warn"
    assert main(["web-check", server["url"]]) == 2                      # 사설 주소 차단
