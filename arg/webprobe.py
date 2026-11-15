"""`arg web-probe` — **허가받은 대상에만** 보내는 능동 점검(T1 결정적 규칙, 모델 호출 없음). OWASP A01(접근 제어)·A05(인젝션: 반사)·A07(인증: 시도 제한).

`arg web-check`(수동: 헤더·본문·이상 입력 1회)와 분리한 이유: 이 도구는 보호 경로에 인증 없이 접근해 보고, 입력값을 넣어 보고, 로그인을 반복 시도한다.
남의 서비스에 보내면 공격과 구분되지 않으므로 **허가 확인 없이는 실행하지 않는다**.

허가 규칙(코드가 강제한다):
1. 대상 호스트가 모두 사설·루프백·링크로컬 주소이면: 허용 목록 파일에 있거나 `--i-own-this-target` 이 있어야 한다.
2. 공개 주소가 하나라도 있으면: **허용 목록 파일에 항목이 있어야 하고**(`--i-own-this-target` 만으로는 안 된다) 추가로 `--allow-public` 이 있어야 한다.
3. 허용 목록 항목은 host(필수)·port(선택)·owner(필수)·confirmation(고정 문구와 정확히 일치)·expires(선택, 지난 날짜면 거부)를 가진다.
보내는 요청: 리디렉션을 따라가지 않는다(다른 호스트로 새지 않게), 총 요청 수 상한(MAX_REQUESTS_DEFAULT), 요청 간격(INTERVAL_DEFAULT), 로그인 시도는 최대 MAX_LOGIN_ATTEMPTS 번,
로그인 점검은 **존재하지 않는 계정 하나**에 틀린 비밀번호만 보낸다(실제 계정 추측·자격 증명 대입 아님). 점검할 경로를 사용자가 직접 지정하지 않으면 아무 요청도 보내지 않는다(경로 탐색·퍼징 없음).
확장(11/14, 허가 대상 한정): (1) **인증 세션**: 쿠키·헤더를 파일(--session-file)이나 환경변수(ARG_PROBE_COOKIE·ARG_PROBE_HEADER)로 받아 반사·로그인·크롤링 요청에만 붙인다. 세션 값은 어떤 출력·오류·결과 파일에도 쓰지 않고(이름만 기록),
리디렉션을 따라가지 않으며 접속 대상 호스트 외로는 보내지 않는다. 접근 제어(A01) 점검은 항상 세션 없이 보낸다.
(2) **허가 대상 안 크롤링**(--crawl-depth): 시작 페이지·robots.txt·sitemap.xml 에서 같은 출처 링크만 깊이·페이지 수 상한 안에서 따라가며 본문·헤더 규칙(오류 노출·디렉터리 목록·민감 파일·CORS·CSP)을 적용한다.
(3) **알려진 노출 경로**(--known-paths): 사전에 정한 소수 경로(.git/HEAD·.env·phpinfo·metrics 등)를 요청하고 **본문 서명이 맞을 때만** 지적한다(SPA 가 모든 경로에 200 을 줘도 오탐이 나지 않게 무작위 경로로 기준선을 먼저 본다).
(4) **로그인 점검 보강**: JSON 본문·GET 폼·추가 필드·CSRF 토큰 자동 추출(--login-csrf). 요청 수 상한은 계획한 만큼 자동으로 잡히되 하드 상한(MAX_REQUESTS_HARD)을 넘지 못한다.
한계: 단순 패턴만 본다 — 인증 없이 200 이 오면 보호 실패로 본다(공개 페이지를 보호 경로로 지정하면 오탐), 반사는 HTML 응답에서 꺾쇠가 그대로 돌아오는지만 본다(JS 컨텍스트·DOM XSS·저장형은 못 본다),
시도 제한은 N번 안에 429/423/Retry-After/잠금 문구가 보이는지만 본다(N번 뒤에 걸리는 제한은 미탐). DNS 가 점검 도중 바뀌는 공격(rebinding)은 막지 못한다."""
from __future__ import annotations

import datetime
import hashlib
import http.client
import ipaddress
import json
import os
import pathlib
import re
import socket
import ssl
import time
import urllib.parse
import uuid

from . import netpin, webrules

CONFIRMATION = "I own this target or have written authorization to test it"
MAX_REQUESTS_DEFAULT = 20
MAX_REQUESTS_HARD = 100
INTERVAL_DEFAULT = 0.5          # 초. 요청 사이 최소 간격
MAX_LOGIN_ATTEMPTS = 10
LOGIN_ATTEMPTS_DEFAULT = 6
MAX_BODY = 65536
LOCK_WORDS = re.compile(r"too many|rate.?limit|locked|try again later|잠겼|잠금|너무 많|제한", re.I)


class ProbeRefused(Exception):
    """허가 조건을 채우지 못해 실행을 거부했다(요청은 하나도 나가지 않았다)."""


class ProbeError(Exception):
    pass


def _addrs(host: str) -> list[ipaddress._BaseAddress]:
    try:
        ips = netpin.resolve(host)
    except OSError as e:
        raise ProbeError(f"주소를 찾지 못했다: {host} ({e})") from None
    if not ips:
        raise ProbeError(f"주소를 찾지 못했다: {host}")
    return ips


def _is_private(ip) -> bool:
    """허가 분류(바꾸지 않는다): 사설·루프백·링크로컬만 --i-own-this-target 으로 허가된다. CGNAT 등 나머지는 공개 취급(허용 목록 필요)."""
    ip = netpin.normalize(ip)
    return ip.is_private or ip.is_loopback or ip.is_link_local


def load_allowlist(path: str | pathlib.Path) -> list[dict]:
    try:
        data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ProbeRefused(f"허용 목록 파일을 읽지 못했다: {e}") from None
    targets = data.get("targets") if isinstance(data, dict) else None
    if not isinstance(targets, list) or not targets:
        raise ProbeRefused('허용 목록 형식 오류: {"targets": [{"host", "owner", "confirmation", …}]} 이어야 한다')
    return targets


def allowlist_entry(targets: list[dict], host: str, port: int) -> dict | None:
    """host(·port)가 맞고 owner·confirmation 이 유효하며 만료되지 않은 항목. 항목이 있는데 요건 미달이면 ProbeRefused(이유 포함)."""
    for t in targets:
        if not isinstance(t, dict) or str(t.get("host", "")).lower() != host.lower():
            continue
        if t.get("port") not in (None, port):
            continue
        if not str(t.get("owner", "")).strip():
            raise ProbeRefused(f"허용 목록 항목 {host} 에 owner(소유·허가 주체)가 없다")
        if t.get("confirmation") != CONFIRMATION:
            raise ProbeRefused(f'허용 목록 항목 {host} 의 confirmation 이 고정 문구와 다르다: "{CONFIRMATION}"')
        exp = t.get("expires")
        if exp:
            try:
                if datetime.date.fromisoformat(str(exp)) < datetime.date.today():
                    raise ProbeRefused(f"허용 목록 항목 {host} 의 허가가 {exp} 에 만료됐다")
            except ValueError:
                raise ProbeRefused(f"허용 목록 항목 {host} 의 expires 형식이 YYYY-MM-DD 가 아니다") from None
        return t
    return None


def authorize(url: str, allowlist: str | pathlib.Path | None = None, i_own_this_target: bool = False, allow_public: bool = False) -> dict:
    """허가 확인. 통과하면 {mode, host, port, scheme, owner} 반환, 아니면 ProbeRefused. 이 함수가 통과해야만 요청을 보낸다."""
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ProbeRefused("http/https URL 만 지원한다")
    host, port = u.hostname, u.port or (443 if u.scheme == "https" else 80)
    entry = allowlist_entry(load_allowlist(allowlist), host, port) if allowlist else None
    if not entry and not i_own_this_target:
        raise ProbeRefused(f"허가 확인이 없어 거부한다: 허용 목록(--allowlist)에 {host} 가 없고 --i-own-this-target 도 없다. 능동 점검은 소유하거나 허가받은 대상에만 한다")
    ips = _addrs(host)
    public = [str(i) for i in ips if not _is_private(i)]
    if public:
        if not entry:
            raise ProbeRefused(f"공개 주소({host} -> {public[0]})는 --i-own-this-target 만으로 허가되지 않는다: 허용 목록 항목(소유자·확인 문구 포함)이 필요하다")
        if not allow_public:
            raise ProbeRefused(f"공개 주소({host} -> {public[0]})는 기본으로 거부한다: 허용 목록에 있어도 --allow-public 을 명시해야 한다")
    # 요청은 이 검사를 통과한 주소로만 보낸다(이름을 다시 해석하지 않는다, #182)
    return {"mode": "allowlist" if entry else "flag", "host": host, "port": port, "scheme": u.scheme, "owner": (entry or {}).get("owner"), "public": bool(public),
            "ips": [str(i) for i in ips]}


class Session:
    """인증 세션(쿠키·헤더). **값은 repr·str·예외·결과 어디에도 나오지 않는다** — 이름만 보인다. 접속 대상 호스트의 요청에만 쓰인다."""

    def __init__(self, headers: dict[str, str]):
        self._h = {}
        for k, v in headers.items():
            if not re.fullmatch(r"[A-Za-z0-9-]+", k) or "\r" in v or "\n" in v:
                raise ProbeError(f"세션 헤더 형식 오류: 이름 {k[:30]!r}")
            self._h[k] = v

    def header_names(self) -> list[str]:
        return sorted(self._h)

    def cookies(self) -> dict[str, str]:
        out = {}
        for part in self._h.get("Cookie", "").split(";"):
            if "=" in part:
                n, v = part.split("=", 1)
                out[n.strip()] = v.strip()
        return out

    def cookie_names(self) -> list[str]:
        return sorted(self.cookies())

    def headers_for_request(self) -> dict[str, str]:
        return {k: v for k, v in self._h.items() if k != "Cookie"}

    def summary(self) -> dict:
        return {"header_names": self.header_names(), "cookie_names": self.cookie_names()}

    def __repr__(self):
        return f"Session(headers={self.header_names()}, cookies={self.cookie_names()})"

    __str__ = __repr__


def load_session(file: str | pathlib.Path | None = None, env=None) -> Session | None:
    """세션 읽기. 파일: 줄마다 `Header-Name: 값`(예: `Cookie: PHPSESSID=…; security=low`, `Authorization: Bearer …`) 또는 `a=b; c=d` 형태(쿠키로 본다).
    환경변수: ARG_PROBE_COOKIE(쿠키 문자열), ARG_PROBE_HEADER(`Name: 값` 한 줄). 파일은 `.gitignore` 되는 로컬 파일을 쓰고 커밋하지 않는다."""
    env = os.environ if env is None else env
    hdrs: dict[str, str] = {}
    if file:
        try:
            text = pathlib.Path(file).read_text(encoding="utf-8")
        except OSError as e:
            raise ProbeError(f"세션 파일을 읽지 못했다: {type(e).__name__}") from None
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            m = re.match(r"^([A-Za-z0-9-]+)\s*:\s*(.+)$", line)
            if m and "=" not in m.group(1):
                hdrs[m.group(1)] = m.group(2).strip()
            elif "=" in line:
                hdrs["Cookie"] = (hdrs["Cookie"] + "; " if "Cookie" in hdrs else "") + line
    if env.get("ARG_PROBE_COOKIE"):
        hdrs["Cookie"] = env["ARG_PROBE_COOKIE"].strip()
    if env.get("ARG_PROBE_HEADER"):
        m = re.match(r"^([A-Za-z0-9-]+)\s*:\s*(.+)$", env["ARG_PROBE_HEADER"].strip())
        if not m:
            raise ProbeError("ARG_PROBE_HEADER 는 `Name: 값` 형식이어야 한다")
        hdrs[m.group(1)] = m.group(2).strip()
    return Session(hdrs) if hdrs else None


class _Prober:
    def __init__(self, url: str, max_requests: int, interval: float, timeout: float, verify_tls: bool = True, sleep=time.sleep, session: Session | None = None,
                 pin_ips: list[str] | None = None):
        u = urllib.parse.urlsplit(url)
        self.pin_ips = pin_ips or [str(i) for i in _addrs(u.hostname)]      # authorize() 가 검사한 주소들. 없으면 지금 한 번 해석해 고정
        self.u, self.max, self.interval, self.timeout, self.verify, self.sleep = u, max_requests, interval, timeout, verify_tls, sleep
        self.session = session
        self.jar: dict[str, str] = {}               # 로그인 점검 중 서버가 준 쿠키(세션 갱신·CSRF 쿠키). 값은 출력하지 않는다
        self.n = 0
        self._last = 0.0
        self.last_set_cookies: list[str] = []          # 마지막 응답의 Set-Cookie 줄들(세션 ID 예측성 점검용, 값은 결과에 남기지 않는다)

    def req(self, method: str, path: str, body: bytes | None = None, *, ctype: str | None = None, use_session: bool = False, use_jar: bool = False) -> tuple[int, dict[str, str], str]:
        if self.n >= self.max:
            raise ProbeError(f"요청 상한({self.max}회)에 도달했다")
        wait = self.interval - (time.monotonic() - self._last)
        if self._last and wait > 0:
            self.sleep(wait)
        u = self.u
        port = u.port or (443 if u.scheme == "https" else 80)
        ctx = None
        if u.scheme == "https":
            ctx = ssl.create_default_context()
            if not self.verify:
                ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        conn = netpin.pinned_connection(u.scheme, u.hostname, self.pin_ips, port, self.timeout, ctx)
        hdrs = {"User-Agent": "arg-web-probe/0", "Accept": "text/html,*/*", "Connection": "close"}
        if body is not None:
            hdrs["Content-Type"] = ctype or "application/x-www-form-urlencoded"
        cookies: dict[str, str] = {}
        if use_session and self.session:
            hdrs.update(self.session.headers_for_request())
            cookies.update(self.session.cookies())
        if use_jar:
            cookies.update(self.jar)
        if cookies:
            hdrs["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
        self.n += 1
        self._last = time.monotonic()
        try:
            conn.request(method, path, body=body, headers=hdrs)       # 리디렉션은 따라가지 않는다. 연결 대상은 항상 점검 대상 호스트 하나뿐이다
            r = conn.getresponse()
            raw = r.getheaders()
            h = {k.lower(): v for k, v in raw}
            self.last_set_cookies = [v for k, v in raw if k.lower() == "set-cookie"]
            if use_jar:
                for k, v in raw:
                    if k.lower() == "set-cookie" and "=" in v.split(";", 1)[0]:
                        n, val = v.split(";", 1)[0].split("=", 1)
                        self.jar[n.strip()] = val.strip()
            text = r.read(MAX_BODY).decode("utf-8", "replace")
            return r.status, h, text
        except (OSError, http.client.HTTPException) as e:
            raise ProbeError(f"요청 실패: {type(e).__name__}") from None         # 예외 문장에 요청 내용이 섞이지 않게 형식만 남긴다
        finally:
            conn.close()


def _f(rule, severity, msg, src):
    return {"rule": rule, "severity": severity, "message": msg, "source": src}


def _join(base_path: str, path: str) -> str:
    return path if path.startswith("/") else "/" + path


KNOWN_PROFILES = tuple(webrules.KNOWN_PATHS)
CRAWL_PAGES_HARD = 40
SESSION_ID_SAMPLES = 3
CRAWL_DEPTH_HARD = 3
_TOKEN_INPUT = re.compile(r"""<input\b[^>]*>""", re.I)
_CSRF_NAME = re.compile(r"csrf|token|authenticity|nonce", re.I)
_CSRF_REJECT = re.compile(r"csrf[^<\n]{0,30}(?:incorrect|invalid|mismatch|missing|expired|failed)|token\s+(?:is\s+)?(?:incorrect|invalid|mismatch|expired)|invalid\s+(?:csrf\s+)?token", re.I)


def known_entries(profiles) -> list:
    """프로필 이름(쉼표·목록)을 (경로, 서명, 설명) 목록으로. 모르는 이름은 ProbeError."""
    names = [n.strip() for p in ([profiles] if isinstance(profiles, str) else list(profiles or [])) for n in p.split(",") if n.strip()]
    bad = [n for n in names if n not in webrules.KNOWN_PATHS]
    if bad:
        raise ProbeError(f"모르는 known-paths 프로필: {', '.join(bad)} (가능: {', '.join(KNOWN_PROFILES)})")
    seen, out = set(), []
    for n in names:
        for e in webrules.KNOWN_PATHS[n]:
            if e[0] not in seen:
                seen.add(e[0])
                out.append(e)
    return out


def planned_requests(protected_paths, reflect_path, login_path, attempts, *, crawl_depth=0, crawl_pages=0, known_n=0, csrf=False, redirect=False, session_id=False) -> int:
    """계획한 요청 수의 **상한**(크롤링은 실제로는 더 적게 쓸 수 있다)."""
    n = len(protected_paths or []) + (1 if reflect_path else 0) + ((attempts * (2 if csrf else 1)) if login_path else 0)
    if crawl_depth > 0:
        n += crawl_pages + 2                  # + robots.txt, sitemap.xml
    if known_n:
        n += known_n + 1                      # + 무작위 경로 기준선
    return n + (1 if redirect else 0) + (SESSION_ID_SAMPLES if session_id else 0)


def _csrf_token(body: str, field: str | None) -> tuple[str | None, str | None]:
    """로그인 페이지 본문에서 (토큰 필드 이름, 값). field 가 `auto` 이거나 None 이면 이름에 csrf/token 이 들어간 hidden 입력을 찾는다."""
    for m in _TOKEN_INPUT.finditer(body):
        tag = m.group(0)
        nm = re.search(r"""\bname\s*=\s*["']?([^"'\s>]+)""", tag, re.I)
        val = re.search(r"""\bvalue\s*=\s*["']([^"']*)["']""", tag, re.I)
        if not nm or not val:
            continue
        name = nm.group(1)
        if (field in (None, "auto") and _CSRF_NAME.search(name) and re.search(r"hidden", tag, re.I)) or (field not in (None, "auto") and name == field):
            return name, val.group(1)
    return None, None


def _page_findings(path: str, status: int, headers: dict[str, str], body: str) -> list[dict]:
    """크롤링한 페이지 하나에 적용하는 규칙(오류 노출·디렉터리 목록·민감 파일·CORS·CSP). 같은 규칙·경로는 한 번만 낸다."""
    out = []
    hit = webrules.error_leak(status, body)
    if hit and hit[1] == "warn":
        out.append(_f("web_error_leak", "warn", f"{path}: 응답 본문에 {hit[0]} 가 노출된다(상태 {status})", "OWASP A10 예외 처리"))
    ls = webrules.dir_listing(body)
    if ls:
        out.append(_f("web_dir_listing", "warn", f"{path}: 디렉터리 목록이 공개돼 있다({len(ls['files'])}개 항목)", "OWASP A02 보안 설정"))
        if ls["sensitive"]:
            out.append(_f("web_sensitive_file", "warn", f"{path}: 목록에 민감해 보이는 파일이 있다: {', '.join(ls['sensitive'][:5])}", "OWASP A02 보안 설정"))
    lists = {k: [v] for k, v in headers.items()}
    for msg, sev in webrules.cors_findings(lists):
        out.append(_f("web_cors_wildcard", sev, f"{path}: {msg}", "OWASP A02 보안 설정(CORS)"))
    weak = webrules.csp_weak(headers.get("content-security-policy", ""))
    if weak:
        out.append(_f("web_csp_weak", "warn", f"{path}: {weak}", "OWASP A02 보안 설정(CSP)"))
    return out


def _crawl(p: _Prober, depth: int, pages: int, out: list, checked: list, skipped: list) -> list[str]:
    """허가 대상 안에서 같은 출처 링크만 BFS. 시작: `/` + robots.txt·sitemap.xml 경로. 페이지 수·깊이 상한. 정적 자산은 요청하지 않는다. 반환: 방문한 경로."""
    seeds = ["/"]
    for path, parse in (("/robots.txt", webrules.robots_paths), ("/sitemap.xml", webrules.sitemap_paths)):
        try:
            st, h, body = p.req("GET", path)
        except ProbeError as e:
            skipped.append(f"{path}: {e}")
            continue
        if st == 200 and "html" not in h.get("content-type", "").lower():
            seeds += parse(body)
    seeds = list(dict.fromkeys(seeds))
    queue = [(s, 0) for s in seeds]
    seen: set[str] = set()
    visited: list[str] = []
    emitted: set[tuple[str, str]] = set()
    while queue and len(visited) < pages:
        path, d = queue.pop(0)
        if path in seen:
            continue
        seen.add(path)
        try:
            st, h, body = p.req("GET", path, use_session=True)
        except ProbeError as e:
            skipped.append(f"{path}: {e}")
            break                                    # 상한 도달·연결 실패면 크롤링을 멈춘다
        visited.append(path)
        for f in _page_findings(path, st, h, body):
            key = (f["rule"], "*" if f["rule"] in ("web_cors_wildcard", "web_csp_weak") else path)      # 헤더 단위 규칙은 사이트 전체에서 한 번만
            if key not in emitted:
                emitted.add(key)
                out.append(f)
        ctype = h.get("content-type", "").lower()
        if d < depth and st == 200 and ("html" in ctype or not ctype):
            for link in webrules.same_origin_links(body, path.split("?")[0]):        # 브라우저와 같은 방식으로(요청한 경로 기준) 상대 링크를 푼다
                if link not in seen:
                    queue.append((link, d + 1))
    checked.append(f"crawl:{len(visited)}pages")
    return visited


def _known_paths(p: _Prober, entries: list, out: list, checked: list, skipped: list) -> None:
    """알려진 노출 경로 요청(세션 없이). 서명이 맞을 때만 지적한다. 먼저 무작위 경로의 응답을 기준선으로 본다(모든 경로에 같은 200 을 주는 앱이면 서명이 맞아도 신중히)."""
    base_status, base_digest = None, None
    try:
        st, h, body = p.req("GET", "/arg-" + uuid.uuid4().hex[:10])
        base_status, base_digest = st, hashlib.sha1(body.encode("utf-8", "replace")).hexdigest()
    except ProbeError as e:
        skipped.append(f"기준선 요청 실패: {e}")
    for path, rx, label in entries:
        try:
            st, h, body = p.req("GET", path)
        except ProbeError as e:
            skipped.append(f"{path}: {e}")
            break
        checked.append(f"known_path:{path}")
        if base_status == 200 and hashlib.sha1(body.encode("utf-8", "replace")).hexdigest() == base_digest:
            continue                                  # 없는 경로와 같은 응답: 서명 판정 대상 아님
        if st in (200, 400, 405, 500) and rx.search(body):
            out.append(_f("web_sensitive_path", "warn", f"{label} ({path})", "OWASP A02 보안 설정"))
            ls = webrules.dir_listing(body)
            if ls and ls["sensitive"]:
                out.append(_f("web_sensitive_file", "warn", f"{path}: 목록에 민감해 보이는 파일이 있다: {', '.join(ls['sensitive'][:5])}", "OWASP A02 보안 설정"))


def probe(url: str, *, allowlist=None, i_own_this_target=False, allow_public=False, protected_paths=None, reflect_path=None, reflect_param=None,
          login_path=None, user_field="username", pass_field="password", attempts=LOGIN_ATTEMPTS_DEFAULT, max_requests=MAX_REQUESTS_DEFAULT,
          interval=INTERVAL_DEFAULT, timeout=10.0, verify_tls=True, sleep=time.sleep,
          session: Session | None = None, crawl_depth=0, crawl_pages=10, known_paths=None, login_method="POST", login_format="form",
          login_extra=None, login_csrf=None, login_page=None, redirect_path=None, redirect_param=None, strict_rate_limit=False,
          session_id_path=None, session_id_cookie=None, session_id_method="POST") -> dict:
    """허가 확인 → 점검. 반환: {decision, findings[], checked[], skipped[], requests, authorization, target, session, crawl}. 허가가 없으면 ProbeRefused(요청 0회).

    max_requests=None 이면 계획한 요청 수(상한)만큼 자동으로 잡는다(하드 상한 MAX_REQUESTS_HARD 를 넘으면 거부)."""
    auth = authorize(url, allowlist, i_own_this_target, allow_public)          # 가장 먼저, 요청 전에
    protected_paths = list(protected_paths or [])
    entries = known_entries(known_paths) if known_paths else []
    if reflect_path and not reflect_param:
        raise ProbeError("--reflect-path 에는 --reflect-param 이 필요하다")
    if redirect_path and not redirect_param:
        raise ProbeError("--redirect-path 에는 --redirect-param 이 필요하다")
    if bool(session_id_path) != bool(session_id_cookie):
        raise ProbeError("--session-id-path 와 --session-id-cookie 는 함께 줘야 한다")
    if not (protected_paths or reflect_path or login_path or crawl_depth or entries or redirect_path or session_id_path):
        raise ProbeError("점검할 경로가 없다: --protected-path, --reflect-path/--reflect-param, --login-path, --crawl-depth, --known-paths 중 하나 이상을 지정한다")
    if not 1 <= attempts <= MAX_LOGIN_ATTEMPTS:
        raise ProbeError(f"--attempts 는 1~{MAX_LOGIN_ATTEMPTS}")
    if not 0 <= crawl_depth <= CRAWL_DEPTH_HARD or not 1 <= crawl_pages <= CRAWL_PAGES_HARD:
        raise ProbeError(f"--crawl-depth 는 0~{CRAWL_DEPTH_HARD}, --crawl-pages 는 1~{CRAWL_PAGES_HARD}")
    if login_method not in ("POST", "GET") or login_format not in ("form", "json"):
        raise ProbeError("--login-method 는 POST|GET, --login-format 은 form|json")
    need = planned_requests(protected_paths, reflect_path, login_path, attempts, crawl_depth=crawl_depth, crawl_pages=crawl_pages, known_n=len(entries), csrf=bool(login_csrf),
                           redirect=bool(redirect_path), session_id=bool(session_id_path))
    if max_requests is None:
        max_requests = max(MAX_REQUESTS_DEFAULT, need)
    if not 1 <= max_requests <= MAX_REQUESTS_HARD:
        raise ProbeError(f"--max-requests 는 1~{MAX_REQUESTS_HARD}")
    if need > max_requests:
        raise ProbeError(f"계획한 요청 {need}회가 상한 {max_requests}회를 넘는다(경로·시도·크롤링 범위를 줄이거나 --max-requests 를 올린다)")
    p = _Prober(url, max_requests, interval, timeout, verify_tls, sleep, session, pin_ips=auth["ips"])
    out, checked, skipped = [], [], []
    visited: list[str] = []

    for path in protected_paths:                                                # A01 (항상 세션 없이)
        st, h, body = p.req("GET", _join("", path))
        checked.append(f"access_control:{path}")
        if st == 200 and not re.search(r"""type\s*=\s*["']?password""", body, re.I):
            out.append(_f("web_access_control", "warn", f"보호 경로 {path} 가 인증 없이 200 으로 열린다", "OWASP A01 접근 제어"))
        elif st == 404:
            skipped.append(f"{path}: 경로 없음(404) — 점검 불가")

    if entries:                                                                 # 알려진 노출 경로(허가 대상 한정)
        _known_paths(p, entries, out, checked, skipped)

    if crawl_depth > 0:                                                         # 허가 대상 안 크롤링
        visited = _crawl(p, crawl_depth, crawl_pages, out, checked, skipped)

    if reflect_path:                                                            # A05 (반사)
        tok = uuid.uuid4().hex[:8]
        canary = f'<arg{tok}x>"'            # 작은따옴표는 넣지 않는다(SQL 오류를 유발하는 이상 입력이 되어 반사 점검과 섞이므로)
        st, h, body = p.req("GET", f"{_join('', reflect_path)}?{urllib.parse.urlencode({reflect_param: canary})}", use_session=True)
        checked.append(f"reflect:{reflect_path}")
        ctype = h.get("content-type", "").lower()
        if st == 404:
            skipped.append(f"{reflect_path}: 경로 없음(404) — 점검 불가")
        elif st in (301, 302, 303, 307, 308) and "login" in h.get("location", "").lower():
            skipped.append(f"{reflect_path}: 로그인 화면으로 이동({st}) — 세션이 없거나 만료됐다(--session-file)")
        elif f"<arg{tok}x>" in body and "json" not in ctype:
            out.append(_f("web_injection_reflect", "warn", f"{reflect_path}?{reflect_param}= 값이 이스케이프 없이 HTML 에 그대로 반사된다(반사형 XSS 후보)", "OWASP A05 인젝션"))

    if redirect_path:                                                           # 열린 리디렉션: 외부 주소를 넣어 Location 이 그대로 나오는지(리디렉션은 따라가지 않는다)
        tok = uuid.uuid4().hex[:8]
        target = f"https://arg-{tok}.invalid/x"
        st, h, body = p.req("GET", f"{_join('', redirect_path)}?{urllib.parse.urlencode({redirect_param: target})}", use_session=True)
        checked.append(f"open_redirect:{redirect_path}")
        if st in (301, 302, 303, 307, 308) and h.get("location", "").startswith(target):
            out.append(_f("web_open_redirect", "warn", f"{redirect_path}?{redirect_param}= 에 넣은 외부 주소로 그대로 리디렉션한다(검증 없음)", "OWASP A01 접근 제어(리디렉션)"))
        elif st == 404:
            skipped.append(f"{redirect_path}: 경로 없음(404) — 점검 불가")

    if session_id_path:                                                         # 세션 ID 예측성: 같은 요청을 3번 보내 숫자가 일정하게 늘어나는지
        ids: list[int] = []
        for _ in range(SESSION_ID_SAMPLES):
            st, h, body = p.req(session_id_method, _join("", session_id_path), b"" if session_id_method == "POST" else None, use_session=True)
            val = None
            for c in p.last_set_cookies:
                nm, _, rest = c.split(";", 1)[0].partition("=")
                if nm.strip() == session_id_cookie:
                    val = rest.strip()
            if val is None or not val.isdigit():
                break
            ids.append(int(val))
        checked.append(f"session_id:{session_id_path}")
        if len(ids) == SESSION_ID_SAMPLES:
            d = [b - a for a, b in zip(ids, ids[1:])]
            if len(set(d)) == 1 and 0 < d[0] <= 1000:
                out.append(_f("web_weak_session_id", "warn", f"세션 ID({session_id_cookie}) 가 연속 요청에서 일정한 간격({d[0]})으로 늘어난다(예측 가능)", "OWASP A07 인증"))
        else:
            skipped.append(f"{session_id_path}: {session_id_cookie} 숫자 쿠키를 {SESSION_ID_SAMPLES}번 받지 못했다 — 판정 불가")

    if login_path:                                                              # A07
        codes, limited, rejected, shapes = [], False, False, set()
        lp = _join("", login_path)
        for _ in range(attempts):
            fields = {user_field: f"arg-probe-{uuid.uuid4().hex[:6]}", pass_field: uuid.uuid4().hex, **(login_extra or {})}     # 존재하지 않는 계정·무작위 비밀번호
            if login_csrf:
                st0, h0, b0 = p.req("GET", _join("", login_page or login_path), use_session=True, use_jar=True)
                nm, val = _csrf_token(b0, login_csrf)
                if nm:
                    fields[nm] = val
            if login_method == "GET":
                st, h, body = p.req("GET", lp + ("&" if "?" in lp else "?") + urllib.parse.urlencode(fields), use_session=True, use_jar=bool(login_csrf))
            elif login_format == "json":
                st, h, body = p.req("POST", lp, json.dumps(fields).encode(), ctype="application/json", use_session=True, use_jar=bool(login_csrf))
            else:
                st, h, body = p.req("POST", lp, urllib.parse.urlencode(fields).encode(), use_session=True, use_jar=bool(login_csrf))
            codes.append(st)
            shapes.add((st, re.sub(r"[0-9a-fA-F]{8,}|\d+", "#", body)[:2000]))         # 응답 모양(상태 + 토큰·숫자를 지운 본문). 시도마다 달라지면 잠금 신호일 수 있다
            if len(codes) == 1 and st in (404, 405) and login_method == "POST":
                skipped.append(f"{login_path}: POST 불가({st}) — 점검 불가")
                break
            if st in (301, 302, 303, 307, 308) and "login" in h.get("location", "").lower() and session is not None:
                skipped.append(f"{login_path}: 로그인 화면으로 이동({st}) — 세션이 없거나 만료됐다")
                rejected = True
                break
            if st in (429, 423) or "retry-after" in h or LOCK_WORDS.search(body):
                limited = True
                break
            if login_csrf and _CSRF_REJECT.search(body):
                skipped.append(f"{login_path}: 서버가 CSRF 토큰을 거부했다 — 시도 제한 여부를 판단할 수 없다")
                rejected = True
                break
        checked.append(f"rate_limit:{login_path}")
        if codes and not rejected and codes[0] not in (404, 405) and not limited:
            same = len(shapes) == 1
            strong = strict_rate_limit and same and len(codes) >= 4        # 확정 지적: 사용자가 "이 앱은 잠금을 응답으로 알린다"고 보증하고(--strict-rate-limit), 응답이 시도마다 완전히 같을 때만
            if strong:
                out.append(_f("web_auth_rate_limit", "warn", f"로그인 {len(codes)}번 연속 실패에도 응답이 모두 같고(상태 {sorted(set(codes))}) 429·잠금·Retry-After 등 제한 신호가 없다", "OWASP A07 인증"))
            else:
                why = "응답이 시도마다 달라졌다(잠금 가능성)" if not same else "응답은 모두 같았다"
                out.append(_f("web_auth_rate_limit", "info", f"로그인 {len(codes)}번 실패 동안 429·잠금·Retry-After 등 제한 신호가 관찰되지 않았다({why}). "
                                                              "조용히 잠그는 앱(같은 문구로 거절)일 수 있어 '제한 없음'으로 단정하지 않는다 — 확정은 --strict-rate-limit 또는 별도 확인", "OWASP A07 인증(관찰)"))

    decision = "warn" if any(f["severity"] == "warn" for f in out) else "pass"
    return {"decision": decision, "findings": out, "checked": checked, "skipped": skipped, "requests": p.n, "authorization": auth,
            "target": f"{auth['scheme']}://{auth['host']}:{auth['port']}", "session": session.summary() if session else None,
            "crawl": {"pages": len(visited), "paths": visited} if crawl_depth > 0 else None}


def markdown(res: dict) -> str:
    a = res["authorization"]
    lines = [f"### 능동 점검(web-probe) — 판정 {res['decision'].upper()}", "",
             f"- 대상 `{res['target']}` · 허가 방식 {a['mode']}" + (f" · 소유자 {a['owner']}" if a.get("owner") else ""),
             f"- 보낸 요청 {res['requests']}회(점검: {', '.join(res['checked']) or '없음'})"]
    if res.get("session"):
        s = res["session"]
        lines.append(f"- 인증 세션 사용: 헤더 {', '.join(s['header_names'])} · 쿠키 이름 {', '.join(s['cookie_names']) or '없음'} (값은 기록하지 않음)")
    if res.get("crawl"):
        lines.append(f"- 크롤링 {res['crawl']['pages']}쪽: {', '.join(res['crawl']['paths'][:12])}")
    for s in res["skipped"]:
        lines.append(f"- ℹ️ {s}")
    if not res["findings"]:
        lines.append("- 지적 없음")
    for f in sorted(res["findings"], key=lambda x: x["severity"] != "warn"):
        lines.append(f"- {'⚠️' if f['severity'] == 'warn' else 'ℹ️'} {f['message']} _(근거: {f['source']})_")
    lines += ["", "_허가받은 대상에만 보낸 능동 점검이며 지정·허가한 범위만 봤습니다. 단순 패턴 판정이라 오탐·미탐이 있을 수 있고, 지적 없음이 안전하다는 뜻은 아닙니다._"]
    return "\n".join(lines)
