"""웹 점검용 **정답 생성기** — 취약점을 알고 심은 작은 연습 앱과 정답표를 함께 만든다(T2: 우리가 정답을 아는 입력).

왜 필요한가: `arg web-check`·`arg web-probe` 같은 점검 규칙이 "실제로 취약한 것을 잡는지(재현율), 안전한 것을 잘못 잡지 않는지(오탐)"는
정답을 아는 대상이 있어야 잴 수 있다. 외부 사이트에는 요청을 보내지 않고, 이 모듈이 만든 앱을 로컬에서 띄워 대조한다.

결정성: 같은 (seed, variant, plant) 이면 항상 같은 명세·정답표·앱 응답이 나온다(시계·네트워크·전역 상태 없음, 난수는 `arg.gen.mt19937`).
안전: 앱은 `127.0.0.1` 에만 바인딩한다(코드에 고정, 다른 주소를 줄 수 없다). 표준 라이브러리만 쓴다. 서버 쪽(API·Job) 코드는 이 모듈을 가져오지 않는다.
한계: 실제 앱의 복잡함(프레임워크·WAF·인증 흐름)을 흉내 내지 못한다. 여기서 재현율이 높다는 것은 "정의한 6가지 단순 패턴을 규칙이 잡는다"는 뜻이지 실제 앱을 다 잡는다는 보증이 아니다."""
from __future__ import annotations

import html
import json
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from .mt19937 import MT19937

WEBLAB_VERSION = 2
BIND_HOST = "127.0.0.1"          # 고정: 이 연습 앱은 루프백 밖으로 열리지 않는다
FAILED_LOGINS_BEFORE_LIMIT = 3   # 안전 변형이 로그인 실패 몇 번 뒤에 429 를 주는지

# 정답표의 한 줄 = 심을 수 있는 취약점 하나. tool 은 이 취약점을 찾아야 하는 점검 도구, rule 은 그 도구가 내는 규칙 이름.
VULNS: dict[str, dict] = {
    "headers_missing":   {"owasp": "A02", "tool": "web-check", "rule": "web_headers_core",     "title": "보안 헤더 누락"},
    "stack_trace":       {"owasp": "A10", "tool": "web-check", "rule": "web_error_leak",       "title": "이상 입력 시 스택 트레이스 노출"},
    "sri_missing":       {"owasp": "A08", "tool": "web-check", "rule": "web_sri_missing",      "title": "외부 스크립트 SRI 없음"},
    "open_admin":        {"owasp": "A01", "tool": "web-probe", "rule": "web_access_control",   "title": "인증 없이 열리는 보호 경로"},
    "reflect_unescaped": {"owasp": "A05", "tool": "web-probe", "rule": "web_injection_reflect", "title": "입력값 이스케이프 없이 반사"},
    "no_rate_limit":     {"owasp": "A07", "tool": "web-probe", "rule": "web_auth_rate_limit",  "title": "로그인 시도 횟수 제한 없음"},
    # v2(11/14): 실제 연습 앱 시험에서 드러난 빈틈을 메우는 규칙의 정답 대응
    "cors_wildcard":     {"owasp": "A02", "tool": "web-check", "rule": "web_cors_wildcard",    "title": "CORS 가 모든 출처 허용(*)"},
    "weak_cookie":       {"owasp": "A02", "tool": "web-check", "rule": "web_cookie_flags",     "title": "쿠키에 HttpOnly·SameSite 없음"},
    "dir_listing":       {"owasp": "A02", "tool": "web-probe", "rule": "web_dir_listing",      "title": "디렉터리 목록 공개(링크로 도달 가능, 민감 파일 포함)"},
    "sensitive_path":    {"owasp": "A02", "tool": "web-probe", "rule": "web_sensitive_path",   "title": "알려진 민감 경로(.git/.env) 공개"},
}
VARIANTS = ("vulnerable", "secure", "mixed")

_ADMIN = ["admin", "console", "internal", "backoffice"]
_REFLECT_PATH = ["search", "find", "lookup"]
_REFLECT_PARAM = ["q", "term", "name", "query"]
_LOGIN = ["login", "signin", "auth"]
_LISTDIR = ["files", "uploads", "backup", "public"]
_SENS = ["/.git/HEAD", "/.env"]
_SENS_BODY = {"/.git/HEAD": "ref: refs/heads/main" + chr(10), "/.env": "DB_PASSWORD=hunter2" + chr(10) + "SECRET_KEY=abc123" + chr(10)}

SAFE_HEADERS = {"Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'", "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer", "Permissions-Policy": "geolocation=()", "Cross-Origin-Opener-Policy": "same-origin",
                "Cross-Origin-Resource-Policy": "same-origin", "Cross-Origin-Embedder-Policy": "require-corp"}
SRI_TAG = '<script src="https://cdn.practice.invalid/lib.js" integrity="sha384-' + "A" * 64 + '" crossorigin="anonymous"></script>'
NO_SRI_TAG = '<script src="https://cdn.practice.invalid/lib.js"></script>'
TRACE = ('Traceback (most recent call last):\n  File "/srv/app/main.py", line 42, in handle\n    cur.execute("SELECT * FROM items WHERE name = \'" + q + "\'")\n'
         'sqlite3.OperationalError: unrecognized token: "\'\'\'"')


class WebLabError(ValueError):
    pass


@dataclass
class WebLabSpec:
    seed: int
    variant: str
    planted: dict[str, bool]
    admin_path: str
    reflect_path: str
    reflect_param: str
    login_path: str
    list_dir: str = "/files/"
    sens_path: str = "/.git/HEAD"
    version: int = WEBLAB_VERSION
    extra: dict = field(default_factory=dict)

    def answer_table(self) -> list[dict]:
        """정답표: 취약점마다 심었는지(planted)와 어떤 도구·규칙이 잡아야 하는지."""
        return [{"id": k, "planted": self.planted[k], **VULNS[k]} for k in VULNS]

    def to_dict(self) -> dict:
        return {"version": self.version, "seed": self.seed, "variant": self.variant, "paths": {"admin": self.admin_path, "reflect": self.reflect_path,
                "reflect_param": self.reflect_param, "login": self.login_path, "list_dir": self.list_dir, "sens_path": self.sens_path}, "answers": self.answer_table()}

    def probe_args(self) -> dict:
        """`arg web-probe` 에 줄 경로 옵션(점검자는 경로를 모른다고 가정하지 않고, 점검할 경로를 사용자가 지정하는 방식이다)."""
        return {"protected_paths": [self.admin_path], "reflect_path": self.reflect_path, "reflect_param": self.reflect_param, "login_path": self.login_path,
                "strict_rate_limit": True, "crawl_depth": 2, "crawl_pages": 8, "known_paths": "common", "max_requests": 60}


def generate(seed: int, variant: str = "mixed", plant: list[str] | None = None) -> WebLabSpec:
    """명세 생성. variant: vulnerable(전부 심음) / secure(하나도 안 심음) / mixed(시드로 절반쯤). plant 를 주면 그 목록만 심는다(variant 무시)."""
    if variant not in VARIANTS:
        raise WebLabError(f"variant 는 {', '.join(VARIANTS)} 중 하나여야 한다: {variant}")
    if plant is not None:
        bad = [p for p in plant if p not in VULNS]
        if bad:
            raise WebLabError(f"모르는 취약점: {', '.join(bad)} (가능: {', '.join(VULNS)})")
    rng = MT19937(int(seed) & 0xFFFFFFFF)
    paths = ("/" + rng.choice(_ADMIN), "/" + rng.choice(_REFLECT_PATH), rng.choice(_REFLECT_PARAM), "/" + rng.choice(_LOGIN))
    flips = {k: rng.random() < 0.5 for k in VULNS}              # 변형과 무관하게 항상 같은 횟수만큼 뽑아 시드 안정성을 유지한다
    list_dir = "/" + rng.choice(_LISTDIR) + "/"
    sens_path = rng.choice(_SENS)
    if plant is not None:
        planted = {k: k in plant for k in VULNS}
    elif variant == "vulnerable":
        planted = {k: True for k in VULNS}
    elif variant == "secure":
        planted = {k: False for k in VULNS}
    else:
        planted = flips
        if all(planted.values()) or not any(planted.values()):  # mixed 가 한쪽으로 쏠리지 않게 첫 항목만 뒤집는다
            first = next(iter(VULNS))
            planted[first] = not planted[first]
    return WebLabSpec(int(seed), variant if plant is None else "custom", planted, *paths, list_dir=list_dir, sens_path=sens_path)


class PracticeApp:
    """명세대로 동작하는 연습 앱. `with PracticeApp(spec) as app:` 으로 쓰고 app.url, app.requests 를 본다. 끝나면 서버를 내린다."""

    def __init__(self, spec: WebLabSpec, port: int = 0):
        self.spec = spec
        self.requests: list[tuple[str, str]] = []
        self.failed_logins = 0
        self._lock = threading.Lock()
        self._srv = ThreadingHTTPServer((BIND_HOST, port), _make_handler(self))
        self._thread = threading.Thread(target=lambda: self._srv.serve_forever(poll_interval=0.02), daemon=True)

    @property
    def url(self) -> str:
        return f"http://{BIND_HOST}:{self._srv.server_port}/"

    def start(self) -> "PracticeApp":
        self._thread.start()
        return self

    def close(self) -> None:
        self._srv.shutdown()
        self._srv.server_close()
        self._thread.join(timeout=5)

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.close()


def _make_handler(app: PracticeApp):
    spec = app.spec
    P = spec.planted

    class Handler(BaseHTTPRequestHandler):
        server_version = "practice"
        sys_version = ""

        def log_message(self, *a):
            pass

        def _send(self, status: int, body: str, ctype: str = "text/html; charset=utf-8", extra: dict | None = None):
            data = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            if not P["headers_missing"]:
                for k, v in SAFE_HEADERS.items():
                    self.send_header(k, v)
            if P["cors_wildcard"]:
                self.send_header("Access-Control-Allow-Origin", "*")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _note(self):
            with app._lock:
                app.requests.append((self.command, self.path))

        def do_GET(self):
            self._note()
            u = urlsplit(self.path)
            q = parse_qs(u.query, keep_blank_values=True)
            if any("'" in v or "\x00" in v for vs in q.values() for v in vs):      # 이상 입력(SQL 따옴표·널 문자)
                if P["stack_trace"]:
                    return self._send(500, f"<pre>{html.escape(TRACE)}</pre>")
                return self._send(400, "<p>잘못된 요청입니다.</p>")
            if u.path == "/":
                tag = NO_SRI_TAG if P["sri_missing"] else SRI_TAG
                cookie = "sid=abc123; Path=/" if P["weak_cookie"] else "sid=abc123; Path=/; HttpOnly; SameSite=Lax"
                return self._send(200, f"<html><head><title>practice</title>{tag}</head><body><h1>practice app</h1>"
                                       f"<a href='{spec.login_path}'>login</a> <a href='{spec.list_dir}'>files</a></body></html>", extra={"Set-Cookie": cookie})
            if u.path == spec.list_dir or u.path + "/" == spec.list_dir:
                if P["dir_listing"]:
                    return self._send(200, f"<html><head><title>Index of {spec.list_dir}</title></head><body><h1>Index of {spec.list_dir}</h1>"
                                           "<a href='../'>Parent Directory</a><ul><li><a href='report.pdf'>report.pdf</a></li><li><a href='db.sql.bak'>db.sql.bak</a></li></ul></body></html>")
                return self._send(403, "<p>접근할 수 없습니다.</p>")
            if u.path == spec.sens_path:
                if P["sensitive_path"]:
                    return self._send(200, _SENS_BODY[spec.sens_path], "text/plain; charset=utf-8")
                return self._send(404, "<p>없음</p>")
            if u.path == spec.admin_path:
                if P["open_admin"]:
                    return self._send(200, "<h1>Admin panel</h1><ul><li>user: alice</li><li>user: bob</li></ul>")
                return self._send(401, "<p>인증이 필요합니다.</p>", extra={"WWW-Authenticate": 'Basic realm="practice"'})
            if u.path == spec.reflect_path:
                val = (q.get(spec.reflect_param) or [""])[0]
                shown = val if P["reflect_unescaped"] else html.escape(val)
                return self._send(200, f"<html><body><p>Results for: {shown}</p></body></html>")
            if u.path == spec.login_path:
                return self._send(200, "<form method='post'><input name='username'><input name='password' type='password'></form>")
            return self._send(404, "<p>없음</p>")

        def do_POST(self):
            self._note()
            u = urlsplit(self.path)
            n = int(self.headers.get("Content-Length") or 0)
            self.rfile.read(min(n, 4096))
            if u.path != spec.login_path:
                return self._send(404, "<p>없음</p>")
            with app._lock:
                app.failed_logins += 1
                over = app.failed_logins > FAILED_LOGINS_BEFORE_LIMIT
            if not P["no_rate_limit"] and over:
                return self._send(429, "<p>too many attempts</p>", extra={"Retry-After": "60"})
            return self._send(401, "<p>아이디 또는 비밀번호가 맞지 않습니다.</p>")

    return Handler


def score_detection(spec: WebLabSpec, findings: list[dict], tools: tuple[str, ...] | None = None) -> dict:
    """점검 결과(findings)를 정답표와 대조한다. 한 취약점은 해당 규칙이 severity=warn 으로 하나라도 나오면 '탐지'로 본다.
    tools 를 주면 그 도구가 맡은 취약점만 센다(예: ("web-check",)). 반환: {tp, fn, fp, tn, recall, precision, per_vuln{id: {planted, detected}}}. 심은 것이 0개면 recall 은 None."""
    warned = {f["rule"] for f in findings if f.get("severity") == "warn"}
    per, tp = {}, 0
    fn = fp = tn = 0
    for k, meta in VULNS.items():
        if tools is not None and meta["tool"] not in tools:
            continue
        planted, detected = spec.planted[k], meta["rule"] in warned
        per[k] = {"planted": planted, "detected": detected}
        if planted and detected:
            tp += 1
        elif planted:
            fn += 1
        elif detected:
            fp += 1
        else:
            tn += 1
    recall = tp / (tp + fn) if tp + fn else None
    precision = tp / (tp + fp) if tp + fp else None
    return {"tp": tp, "fn": fn, "fp": fp, "tn": tn, "recall": recall, "precision": precision, "per_vuln": per}


def dumps(spec: WebLabSpec) -> str:
    return json.dumps(spec.to_dict(), ensure_ascii=False, indent=1)
