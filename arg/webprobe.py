"""`arg web-probe` — **허가받은 대상에만** 보내는 능동 점검(T1 결정적 규칙, 모델 호출 없음). OWASP A01(접근 제어)·A05(인젝션: 반사)·A07(인증: 시도 제한).

`arg web-check`(수동: 헤더·본문·이상 입력 1회)와 분리한 이유: 이 도구는 보호 경로에 인증 없이 접근해 보고, 입력값을 넣어 보고, 로그인을 반복 시도한다.
남의 서비스에 보내면 공격과 구분되지 않으므로 **허가 확인 없이는 실행하지 않는다**.

허가 규칙(코드가 강제한다):
1. 대상 호스트가 모두 사설·루프백·링크로컬 주소이면: 허용 목록 파일에 있거나 `--i-own-this-target` 이 있어야 한다.
2. 공개 주소가 하나라도 있으면: **허용 목록 파일에 항목이 있어야 하고**(`--i-own-this-target` 만으로는 안 된다) 추가로 `--allow-public` 이 있어야 한다.
3. 허용 목록 항목은 host(필수)·port(선택)·owner(필수)·confirmation(고정 문구와 정확히 일치)·expires(선택, 지난 날짜면 거부)를 가진다.
보내는 요청: 리디렉션을 따라가지 않는다(다른 호스트로 새지 않게), 총 요청 수 상한(MAX_REQUESTS_DEFAULT), 요청 간격(INTERVAL_DEFAULT), 로그인 시도는 최대 MAX_LOGIN_ATTEMPTS 번,
로그인 점검은 **존재하지 않는 계정 하나**에 틀린 비밀번호만 보낸다(실제 계정 추측·자격 증명 대입 아님). 점검할 경로를 사용자가 직접 지정하지 않으면 아무 요청도 보내지 않는다(경로 탐색·퍼징 없음).
한계: 단순 패턴만 본다 — 인증 없이 200 이 오면 보호 실패로 본다(공개 페이지를 보호 경로로 지정하면 오탐), 반사는 HTML 응답에서 꺾쇠가 그대로 돌아오는지만 본다(JS 컨텍스트·DOM XSS·저장형은 못 본다),
시도 제한은 N번 안에 429/423/Retry-After/잠금 문구가 보이는지만 본다(N번 뒤에 걸리는 제한은 미탐). DNS 가 점검 도중 바뀌는 공격(rebinding)은 막지 못한다."""
from __future__ import annotations

import datetime
import http.client
import ipaddress
import json
import pathlib
import re
import socket
import ssl
import time
import urllib.parse
import uuid

CONFIRMATION = "I own this target or have written authorization to test it"
MAX_REQUESTS_DEFAULT = 20
MAX_REQUESTS_HARD = 50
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
        infos = socket.getaddrinfo(host, None)
    except OSError as e:
        raise ProbeError(f"주소를 찾지 못했다: {host} ({e})") from None
    return [ipaddress.ip_address(i[4][0].split("%")[0]) for i in infos]


def _is_private(ip) -> bool:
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
    return {"mode": "allowlist" if entry else "flag", "host": host, "port": port, "scheme": u.scheme, "owner": (entry or {}).get("owner"), "public": bool(public)}


class _Prober:
    def __init__(self, url: str, max_requests: int, interval: float, timeout: float, verify_tls: bool = True, sleep=time.sleep):
        u = urllib.parse.urlsplit(url)
        self.u, self.max, self.interval, self.timeout, self.verify, self.sleep = u, max_requests, interval, timeout, verify_tls, sleep
        self.n = 0
        self._last = 0.0

    def req(self, method: str, path: str, body: bytes | None = None) -> tuple[int, dict[str, str], str]:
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
        conn = (http.client.HTTPSConnection(u.hostname, port, timeout=self.timeout, context=ctx) if ctx else http.client.HTTPConnection(u.hostname, port, timeout=self.timeout))
        hdrs = {"User-Agent": "arg-web-probe/0", "Accept": "text/html,*/*", "Connection": "close"}
        if body is not None:
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        self.n += 1
        self._last = time.monotonic()
        try:
            conn.request(method, path, body=body, headers=hdrs)       # 리디렉션은 따라가지 않는다
            r = conn.getresponse()
            h = {k.lower(): v for k, v in r.getheaders()}
            text = r.read(MAX_BODY).decode("utf-8", "replace")
            return r.status, h, text
        except (OSError, http.client.HTTPException) as e:
            raise ProbeError(f"요청 실패: {e}") from None
        finally:
            conn.close()


def _f(rule, severity, msg, src):
    return {"rule": rule, "severity": severity, "message": msg, "source": src}


def _join(base_path: str, path: str) -> str:
    return path if path.startswith("/") else "/" + path


def planned_requests(protected_paths, reflect_path, login_path, attempts) -> int:
    return len(protected_paths or []) + (1 if reflect_path else 0) + (attempts if login_path else 0)


def probe(url: str, *, allowlist=None, i_own_this_target=False, allow_public=False, protected_paths=None, reflect_path=None, reflect_param=None,
          login_path=None, user_field="username", pass_field="password", attempts=LOGIN_ATTEMPTS_DEFAULT, max_requests=MAX_REQUESTS_DEFAULT,
          interval=INTERVAL_DEFAULT, timeout=10.0, verify_tls=True, sleep=time.sleep) -> dict:
    """허가 확인 → 점검. 반환: {decision, findings[], checked[], skipped[], requests, authorization, target}. 허가가 없으면 ProbeRefused(요청 0회)."""
    auth = authorize(url, allowlist, i_own_this_target, allow_public)          # 가장 먼저, 요청 전에
    protected_paths = list(protected_paths or [])
    if reflect_path and not reflect_param:
        raise ProbeError("--reflect-path 에는 --reflect-param 이 필요하다")
    if not (protected_paths or reflect_path or login_path):
        raise ProbeError("점검할 경로가 없다: --protected-path, --reflect-path/--reflect-param, --login-path 중 하나 이상을 지정한다(경로 탐색은 하지 않는다)")
    if not 1 <= attempts <= MAX_LOGIN_ATTEMPTS:
        raise ProbeError(f"--attempts 는 1~{MAX_LOGIN_ATTEMPTS}")
    if not 1 <= max_requests <= MAX_REQUESTS_HARD:
        raise ProbeError(f"--max-requests 는 1~{MAX_REQUESTS_HARD}")
    need = planned_requests(protected_paths, reflect_path, login_path, attempts)
    if need > max_requests:
        raise ProbeError(f"계획한 요청 {need}회가 상한 {max_requests}회를 넘는다(경로·시도 횟수를 줄이거나 --max-requests 를 올린다)")
    p = _Prober(url, max_requests, interval, timeout, verify_tls, sleep)
    out, checked, skipped = [], [], []

    for path in protected_paths:                                                # A01
        st, h, body = p.req("GET", _join("", path))
        checked.append(f"access_control:{path}")
        if st == 200 and not re.search(r"""type\s*=\s*["']?password""", body, re.I):
            out.append(_f("web_access_control", "warn", f"보호 경로 {path} 가 인증 없이 200 으로 열린다", "OWASP A01 접근 제어"))
        elif st == 404:
            skipped.append(f"{path}: 경로 없음(404) — 점검 불가")

    if reflect_path:                                                            # A05 (반사)
        tok = uuid.uuid4().hex[:8]
        canary = f'<arg{tok}x>"'            # 작은따옴표는 넣지 않는다(SQL 오류를 유발하는 이상 입력이 되어 반사 점검과 섞이므로)
        st, h, body = p.req("GET", f"{_join('', reflect_path)}?{urllib.parse.urlencode({reflect_param: canary})}")
        checked.append(f"reflect:{reflect_path}")
        ctype = h.get("content-type", "").lower()
        if st == 404:
            skipped.append(f"{reflect_path}: 경로 없음(404) — 점검 불가")
        elif f"<arg{tok}x>" in body and "json" not in ctype:
            out.append(_f("web_injection_reflect", "warn", f"{reflect_path}?{reflect_param}= 값이 이스케이프 없이 HTML 에 그대로 반사된다(반사형 XSS 후보)", "OWASP A05 인젝션"))

    if login_path:                                                              # A07
        codes, limited = [], False
        for _ in range(attempts):
            form = urllib.parse.urlencode({user_field: f"arg-probe-{uuid.uuid4().hex[:6]}", pass_field: uuid.uuid4().hex}).encode()   # 존재하지 않는 계정·무작위 비밀번호
            st, h, body = p.req("POST", _join("", login_path), form)
            codes.append(st)
            if len(codes) == 1 and st in (404, 405):
                skipped.append(f"{login_path}: POST 불가({st}) — 점검 불가")
                break
            if st in (429, 423) or "retry-after" in h or LOCK_WORDS.search(body):
                limited = True
                break
        checked.append(f"rate_limit:{login_path}")
        if codes and codes[0] not in (404, 405) and not limited:
            out.append(_f("web_auth_rate_limit", "warn", f"로그인 {len(codes)}번 연속 실패에도 429·잠금·Retry-After 등 제한이 관찰되지 않았다(상태 {sorted(set(codes))})", "OWASP A07 인증"))

    decision = "warn" if any(f["severity"] == "warn" for f in out) else "pass"
    return {"decision": decision, "findings": out, "checked": checked, "skipped": skipped, "requests": p.n, "authorization": auth,
            "target": f"{auth['scheme']}://{auth['host']}:{auth['port']}"}


def markdown(res: dict) -> str:
    a = res["authorization"]
    lines = [f"### 능동 점검(web-probe) — 판정 {res['decision'].upper()}", "",
             f"- 대상 `{res['target']}` · 허가 방식 {a['mode']}" + (f" · 소유자 {a['owner']}" if a.get("owner") else ""),
             f"- 보낸 요청 {res['requests']}회(점검: {', '.join(res['checked']) or '없음'})"]
    for s in res["skipped"]:
        lines.append(f"- ℹ️ {s}")
    if not res["findings"]:
        lines.append("- 지적 없음")
    for f in res["findings"]:
        lines.append(f"- ⚠️ {f['message']} _(근거: {f['source']})_")
    lines += ["", "_허가받은 대상에만 보낸 능동 점검이며 지정한 경로만 봤습니다. 단순 패턴 판정이라 오탐·미탐이 있을 수 있고, 지적 없음이 안전하다는 뜻은 아닙니다._"]
    return "\n".join(lines)
