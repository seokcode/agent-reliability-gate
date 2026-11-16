"""11/14 커버리지 보강: 공유 응답 규칙(webrules)·인증 세션·크롤링·알려진 경로·로그인 점검 보강. 외부 네트워크 없음(루프백 임시 서버)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from arg import webcheck as wc
from arg import webprobe as wp
from arg import webrules as wr
from arg.cli import main

SECRET = "SESSVALUE-9f3a1c-do-not-leak"


class Srv:
    """route(handler, method, path, headers, body) -> (status, headers dict, body str). 받은 요청을 log 에 남긴다."""

    def __init__(self, route):
        self.log = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _do(self, method):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n).decode("utf-8", "replace") if n else ""
                outer.log.append({"method": method, "path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
                st, hd, text = route(method, self.path, self.headers, body)
                data = text.encode()
                self.send_response(st)
                hd = dict(hd)
                hd.setdefault("Content-Type", "text/html; charset=utf-8")
                hd["Content-Length"] = str(len(data))
                for k, v in hd.items():
                    for vv in (v if isinstance(v, list) else [v]):
                        self.send_header(k, vv)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._do("GET")

            def do_POST(self):
                self._do("POST")

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.t = threading.Thread(target=lambda: self.srv.serve_forever(poll_interval=0.02), daemon=True)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.srv.server_port}/"

    def __enter__(self):
        self.t.start()
        return self

    def __exit__(self, *e):
        self.srv.shutdown()
        self.srv.server_close()


def _probe(app, **kw):
    kw.setdefault("interval", 0)
    kw.setdefault("i_own_this_target", True)
    return wp.probe(app.url, **kw)


# ---- 오류 노출(A10) ---------------------------------------------------------
JUICE_ERR = ('<html><body><h1>Error: Unexpected path</h1><ul><li> &nbsp; &nbsp;at /juice-shop/build/routes/fileServer.js:59:18</li>'
             '<li> &nbsp; &nbsp;at /juice-shop/node_modules/express/lib/router/layer.js:95:5</li></ul></body></html>')


def test_html_rendered_js_stack_is_detected_but_prose_is_not():
    assert wr.error_leak(400, JUICE_ERR)[1] == "warn"
    assert wr.error_leak(200, "<p>We arrived at the station at 10:15 and left at noon.</p>") is None
    assert wr.error_leak(200, "<li>at /app/x.js:1:2</li>") is None            # 프레임 1개만으로는 지적하지 않는다
    assert wr.error_leak(200, "<b>Warning</b>: mysqli_connect(): (HY000/2002) in /var/www/html/x.php on line 12")[0].startswith("PHP")


def test_webcheck_applies_error_rule_to_first_response():
    with Srv(lambda m, p, h, b: (500, {}, JUICE_ERR)) as app:
        res = wc.evaluate(wc.fetch(app.url, allow_private=True, probe=False))
    assert any(f["rule"] == "web_error_leak" and f["severity"] == "warn" for f in res["findings"])


# ---- CORS·CSP·디렉터리 목록 ---------------------------------------------------
def test_cors_and_csp_rules():
    assert wr.cors_findings({"access-control-allow-origin": ["*"]})[0][1] == "warn"
    assert wr.cors_findings({"access-control-allow-origin": ["null"]})
    assert wr.cors_findings({"access-control-allow-origin": ["https://a.example"]}) == []
    assert wr.csp_weak("default-src 'self'; script-src 'self' 'unsafe-inline'")
    assert wr.csp_weak("script-src 'self' https://cdn.example.com") is None
    assert wr.csp_weak("default-src 'self'") is None and wr.csp_weak("") is None


LISTING = "<html><head><title>listing directory /ftp</title></head><body><a href='/ftp/acquisitions.md'>a</a><a href='/ftp/backup.kdbx'>b</a><a href='/ftp/x.pyc'>c</a><a href='..'>up</a></body></html>"


def test_dir_listing_and_sensitive_files():
    ls = wr.dir_listing(LISTING)
    assert ls["files"] == ["acquisitions.md", "backup.kdbx", "x.pyc"] and ls["sensitive"] == ["backup.kdbx", "x.pyc"]
    assert wr.dir_listing("<h1>Welcome</h1><a href='/about'>about</a>") is None


# ---- 알려진 경로: 서명 + SPA 기준선 -----------------------------------------------
def test_known_paths_need_signature_and_ignore_spa_catch_all():
    spa = "<html><app-root></app-root></html>"
    with Srv(lambda m, p, h, b: (200, {}, spa)) as app:                      # 모든 경로에 같은 200
        res = _probe(app, known_paths="common")
    assert res["findings"] == []
    def route(m, p, h, b):
        return (200, {"Content-Type": "text/plain"}, "ref: refs/heads/main\n") if p == "/.git/HEAD" else (404, {}, "nope")
    with Srv(route) as app:
        res = _probe(app, known_paths="common")
    f = [x for x in res["findings"] if x["rule"] == "web_sensitive_path"]
    assert len(f) == 1 and ".git/HEAD" in f[0]["message"]
    assert not any(".env" in x["message"] for x in res["findings"])


def test_unknown_profile_is_rejected():
    with Srv(lambda *a: (200, {}, "x")) as app:
        with pytest.raises(wp.ProbeError, match="프로필"):
            _probe(app, known_paths="nope")
        assert app.log == []


# ---- 크롤링 --------------------------------------------------------------------
def test_crawl_is_same_origin_depth_and_page_limited():
    pages = {"/": "<a href='/a'>a</a><a href='http://other.invalid/x'>o</a><img src='/logo.png'><script src='/app.js'></script>",
             "/a": "<a href='/b'>b</a>", "/b": "<a href='/c'>c</a>", "/c": "end"}
    def route(m, p, h, b):
        return (200, {}, pages[p]) if p in pages else (404, {}, "")
    with Srv(route) as app:
        res = _probe(app, crawl_depth=2, crawl_pages=10)
    paths = [r["path"] for r in app.log]
    assert res["crawl"]["paths"] == ["/", "/a", "/b"]                          # 깊이 2: / → a → b, c 는 깊이 3
    assert "/logo.png" not in paths and "/app.js" not in paths and not any("other.invalid" in p for p in paths)
    with Srv(route) as app:
        res = _probe(app, crawl_depth=3, crawl_pages=2)
    assert len(res["crawl"]["paths"]) == 2


def test_crawl_uses_robots_and_finds_listing_with_sensitive_file():
    def route(m, p, h, b):
        if p == "/robots.txt":
            return 200, {"Content-Type": "text/plain"}, "User-agent: *\nDisallow: /ftp\n"
        if p == "/ftp":
            return 200, {}, LISTING
        return (200, {}, "<p>home</p>") if p == "/" else (404, {}, "")
    with Srv(route) as app:
        res = _probe(app, crawl_depth=1)
    rules = {f["rule"] for f in res["findings"]}
    assert {"web_dir_listing", "web_sensitive_file"} <= rules


# ---- 인증 세션 ---------------------------------------------------------------------
def test_session_values_never_appear_and_a01_is_sent_without_session(tmp_path, capsys):
    f = tmp_path / "s.txt"
    f.write_text(f"PHPSESSID={SECRET}; security=low\n", encoding="utf-8")
    sess = wp.load_session(f)
    assert SECRET not in repr(sess) and SECRET not in str(sess) and sess.cookie_names() == ["PHPSESSID", "security"]
    def route(m, p, h, b):
        return (200, {}, "<p>reflected: " + p + "</p>")
    with Srv(route) as app:
        res = _probe(app, session=sess, protected_paths=["/admin"], reflect_path="/r", reflect_param="q", crawl_depth=1)
    by = {r["path"].split("?")[0]: r["headers"].get("cookie") for r in app.log}
    assert by["/admin"] is None                                                 # A01 은 세션 없이
    assert SECRET in (by["/r"] or "") and SECRET in (by["/"] or "")             # 반사·크롤링에는 세션
    assert SECRET not in json.dumps(res) and SECRET not in wp.markdown(res)
    assert res["session"]["cookie_names"] == ["PHPSESSID", "security"]


def test_session_from_environment_and_header_validation(monkeypatch):
    monkeypatch.setenv("ARG_PROBE_COOKIE", f"a={SECRET}")
    monkeypatch.setenv("ARG_PROBE_HEADER", "Authorization: Bearer xyz")
    s = wp.load_session()
    assert s.header_names() == ["Authorization", "Cookie"]
    with pytest.raises(wp.ProbeError):
        wp.Session({"Bad Name": "v"})
    with pytest.raises(wp.ProbeError):
        wp.Session({"X": "a" + chr(13) + chr(10) + "Injected: 1"})


def test_session_is_not_forwarded_across_origins_in_webcheck():
    with Srv(lambda m, p, h, b: (200, {}, "<p>other origin</p>")) as other:
        def route(m, p, h, b):
            return 302, {"Location": other.url}, ""
        with Srv(route) as first:
            wc.fetch(first.url, allow_private=True, probe=False, session_headers={"Cookie": f"s={SECRET}"})
        assert first.log[0]["headers"].get("cookie") == f"s={SECRET}"
        assert other.log and "cookie" not in other.log[0]["headers"]            # 다른 포트=다른 출처이므로 세션을 빼고 요청한다


def test_cli_web_probe_session_file_keeps_secret_out_of_outputs(tmp_path, capsys):
    sf = tmp_path / "s.txt"
    sf.write_text(f"sid={SECRET}\n", encoding="utf-8")
    with Srv(lambda m, p, h, b: (200, {}, "<p>x</p>")) as app:
        out = tmp_path / "o.json"
        rc = main(["web-probe", app.url, "--i-own-this-target", "--session-file", str(sf), "--crawl-depth", "1", "--interval", "0", "--out", str(out), "--md", str(tmp_path / "o.md")])
    assert rc == 0
    assert SECRET not in out.read_text(encoding="utf-8") and SECRET not in (tmp_path / "o.md").read_text(encoding="utf-8") and SECRET not in capsys.readouterr().out


# ---- 로그인 점검 보강 ------------------------------------------------------------------
def _login_app(reject_token=False):
    state = {"n": 0}
    def route(m, p, h, b):
        if p.startswith("/login") and m == "GET" and "Login=Login" not in p:
            state["n"] += 1
            return 200, {"Set-Cookie": f"sid=s{state['n']}; Path=/"}, f"<form><input type='hidden' name='user_token' value='tok{state['n']}'></form>"
        if p.startswith("/login"):
            return 200, {}, "CSRF token is incorrect" if reject_token else "<p>Username and/or password incorrect.</p>"
        return 404, {}, ""
    return route


def test_login_csrf_token_flow_detects_missing_rate_limit():
    with Srv(_login_app()) as app:
        res = _probe(app, login_path="/login", login_csrf="auto", login_method="GET", login_extra={"Login": "Login"}, attempts=3)
    assert any(f["rule"] == "web_auth_rate_limit" for f in res["findings"]) and res["requests"] == 6
    posts = [r for r in app.log if "Login=Login" in r["path"]]
    assert len(posts) == 3 and all("user_token=tok" in r["path"] for r in posts)
    assert posts[1]["headers"]["cookie"] == "sid=s2"                          # 서버가 준 쿠키를 이어서 보냈다


def test_login_csrf_rejection_is_reported_as_unknown_not_as_finding():
    with Srv(_login_app(reject_token=True)) as app:
        res = _probe(app, login_path="/login", login_csrf="auto", login_method="GET", login_extra={"Login": "Login"}, attempts=3)
    assert res["findings"] == [] and any("CSRF" in s for s in res["skipped"])


def test_login_json_body():
    def route(m, p, h, b):
        return (200, {}, "ok") if m == "POST" else (404, {}, "")
    with Srv(route) as app:
        res = _probe(app, login_path="/rest/user/login", login_format="json", user_field="email", attempts=2)
    post = [r for r in app.log if r["method"] == "POST"][0]
    assert post["headers"]["content-type"] == "application/json" and set(json.loads(post["body"])) == {"email", "password"}
    assert res["requests"] == 2


# ---- 요청 수 상한 ---------------------------------------------------------------------
def test_request_budget_is_planned_and_auto_sized():
    assert wp.planned_requests(["/a"], "/r", "/l", 4, crawl_depth=2, crawl_pages=8, known_n=9, csrf=True) == 1 + 1 + 8 + 10 + 10
    with Srv(lambda *a: (404, {}, "")) as app:
        with pytest.raises(wp.ProbeError, match="상한"):
            _probe(app, crawl_depth=2, crawl_pages=30, max_requests=10)
        r = _probe(app, crawl_depth=1, crawl_pages=5, max_requests=None)
        assert r["requests"] <= 7
        with pytest.raises(wp.ProbeError, match="--max-requests"):
            _probe(app, crawl_depth=3, crawl_pages=40, known_paths="common,wordpress,juice-shop", protected_paths=["/a"] * 60, max_requests=None)


# ---- 열린 리디렉션·세션 ID 예측성·CSP 우회 호스트 ---------------------------------------------
def test_open_redirect_rule():
    def vuln(m, p, h, b):
        import urllib.parse as up
        q = up.parse_qs(up.urlsplit(p).query)
        return (302, {"Location": q["to"][0]}, "") if "to" in q else (404, {}, "")
    def safe(m, p, h, b):
        return (302, {"Location": "/home"}, "")
    with Srv(vuln) as app:
        assert any(f["rule"] == "web_open_redirect" for f in _probe(app, redirect_path="/go", redirect_param="to")["findings"])
    with Srv(safe) as app:
        assert _probe(app, redirect_path="/go", redirect_param="to")["findings"] == []


def test_weak_session_id_sequential_vs_random():
    # Distinctive values: the check below must not match the random test-server port (it did with 101 and port 33101).
    cnt = {"n": 7_340_000}
    def seq(m, p, h, b):
        cnt["n"] += 1
        return 200, {"Set-Cookie": f"dvwaSession={cnt['n']}; Path=/"}, "ok"
    import uuid
    def rnd(m, p, h, b):
        return 200, {"Set-Cookie": f"dvwaSession={uuid.uuid4().int % 10**9}; Path=/"}, "ok"
    with Srv(seq) as app:
        res = _probe(app, session_id_path="/id", session_id_cookie="dvwaSession")
    assert any(f["rule"] == "web_weak_session_id" for f in res["findings"]) and "7340001" not in json.dumps(res)   # session values are not echoed
    with Srv(rnd) as app:
        assert _probe(app, session_id_path="/id", session_id_cookie="dvwaSession")["findings"] == []


def test_csp_with_user_content_host_is_flagged():
    assert "pastebin.com" in wr.csp_weak("script-src 'self' https://pastebin.com hastebin.com")
    assert wr.csp_weak("script-src 'self' https://cdn.example.com") is None


def test_crawl_does_not_follow_state_changing_links():
    links = wr.same_origin_links("<a href='/logout.php'>x</a><a href='/items/delete?id=1'>d</a><a href='/about'>a</a>", "/")
    assert links == ["/about"]


# ---- 로그인 시도 제한: 조용한 잠금 앱 오탐 방지 --------------------------------------------------
def _silent_lock_app():
    state = {"n": 0}
    def route(m, p, h, b):
        state["n"] += 1
        return 401, {}, '{"message":"Invalid username or password"}'        # 5번 뒤 서버가 몰래 잠가도 같은 문구(Grafana 방식)
    return route


def test_silent_lock_app_is_not_asserted_as_missing_rate_limit():
    with Srv(_silent_lock_app()) as app:
        res = _probe(app, login_path="/login", login_format="json", user_field="user", attempts=6)
    f = [x for x in res["findings"] if x["rule"] == "web_auth_rate_limit"]
    assert len(f) == 1 and f[0]["severity"] == "info" and "단정하지 않는다" in f[0]["message"]
    assert res["decision"] == "pass"                                            # 경고(warn)가 없으므로 판정에 영향을 주지 않는다


def test_strict_flag_confirms_only_when_responses_identical_and_enough_attempts():
    with Srv(_silent_lock_app()) as app:
        res = _probe(app, login_path="/login", attempts=6, strict_rate_limit=True)
    assert [x["severity"] for x in res["findings"] if x["rule"] == "web_auth_rate_limit"] == ["warn"]
    with Srv(_silent_lock_app()) as app:                                        # 시도 3번은 근거가 약해 strict 여도 info
        res = _probe(app, login_path="/login", attempts=3, strict_rate_limit=True)
    assert [x["severity"] for x in res["findings"] if x["rule"] == "web_auth_rate_limit"] == ["info"]


def test_changing_responses_never_confirm_even_with_strict():
    cnt = {"n": 0}
    def route(m, p, h, b):
        cnt["n"] += 1
        return (401, {}, "invalid") if cnt["n"] <= 3 else (401, {}, "invalid, please wait")
    with Srv(route) as app:
        res = _probe(app, login_path="/login", attempts=6, strict_rate_limit=True)
    f = [x for x in res["findings"] if x["rule"] == "web_auth_rate_limit"]
    assert f[0]["severity"] == "info" and "달라졌다" in f[0]["message"]
