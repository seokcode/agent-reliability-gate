"""배포된 URL 의 **응답 헤더**를 점검한다(T1 결정적 규칙, 모델 호출 없음). 설정 파일 규칙(`infra_rules.web_headers_*`)과 같은 기준(OWASP Secure Headers Project)을
실제로 나가는 응답에 적용한다 — 설정 파일에는 있어도 프록시·CDN 에서 사라지거나, 설정 파일에 없어도 앞단이 붙이는 경우를 잡는다.

안전(11/14 완화판): 사용자가 지정한 URL 에 **페이지 GET 1회(+리디렉션)와 이상 입력 GET 1회, 요청 최대 2회**를 보낸다. 이전 판(GET 1회·본문 안 읽음)에서 두 가지를 완화했다:
(1) 응답 본문을 **크기 상한(MAX_BODY) 안에서 읽는다** — 외부 스크립트 SRI·혼합 콘텐츠·비밀번호 폼 점검용.
(2) 같은 경로에 이상 입력(따옴표·널 문자 쿼리) GET 1회를 더 보낸다 — 스택 트레이스 노출 점검용(`--no-probe` 로 끄면 이전처럼 1회).
그대로인 것: http/https 만, 리디렉션 최대 3번(이상 입력 요청은 리디렉션을 따라가지 않는다), 타임아웃, 기본으로 사설·루프백 주소 차단(`allow_private=False`, 로컬 시험은 `--allow-private`).
이 도구는 **수동적 점검**이다: 로그인·쓰기·반복 요청을 하지 않는다. 능동 점검(접근 제어·반사·로그인 제한)은 허가 확인이 필요한 별도 도구 `arg web-probe`.
한계: 헤더·본문 패턴만 본다(CSP 정책 내용의 적정성은 판단하지 않는다). 경로별·인증 후 응답의 차이는 보지 못한다. 이상 입력 한 번에 오류를 안 내는 앱의 오류 노출은 못 잡는다(미탐). 서버 시각·캐시에 따라 달라질 수 있다."""
from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
import urllib.parse

from . import webrules
from .infra_rules import CORE_HEADERS, DEPRECATED_HEADERS, EXTRA_HEADERS

MAX_REDIRECTS = 3
MAX_BODY = 262144            # 본문은 이 바이트까지만 읽는다(256KiB). 넘으면 body_truncated=True
PROBE_QUERY = "arg_probe=%27%22%3C%00"      # 이상 입력: 작은따옴표·큰따옴표·꺾쇠·널 문자(읽기 전용 GET 이라 상태를 바꾸지 않는다)
TEXT_TYPES = ("text/", "json", "xml", "javascript")
HSTS_MIN_AGE = 15552000      # 180일: OWASP 계열 권장의 하한으로 널리 쓰이는 값(제안 기준이며 정책 문서가 아니다)


class WebCheckError(Exception):
    pass


def _check_host(host: str, allow_private: bool) -> None:
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as e:
        raise WebCheckError(f"주소를 찾지 못했다: {host} ({e})") from None
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not allow_private and (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast):
            raise WebCheckError(f"사설·루프백 주소는 기본으로 막는다: {host} -> {ip} (로컬 시험은 --allow-private)")


def _once(u, path: str, allow_private: bool, timeout: float, verify_tls: bool, extra_headers: dict | None = None):
    """요청 한 번(리디렉션 안 따라감). 반환: (status, headers{소문자:[값…]}, body_text, truncated). 본문은 텍스트 계열만 MAX_BODY 까지 읽는다."""
    if u.scheme not in ("http", "https") or not u.hostname:
        raise WebCheckError("http/https URL 만 지원한다")
    _check_host(u.hostname, allow_private)
    port = u.port or (443 if u.scheme == "https" else 80)
    ctx = None
    if u.scheme == "https":
        ctx = ssl.create_default_context()
        if not verify_tls:
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    conn = (http.client.HTTPSConnection(u.hostname, port, timeout=timeout, context=ctx) if ctx else http.client.HTTPConnection(u.hostname, port, timeout=timeout))
    try:
        hdrs_out = {"User-Agent": "arg-web-check/1", "Accept": "text/html,*/*", "Connection": "close"}
        hdrs_out.update(extra_headers or {})
        conn.request("GET", path, headers=hdrs_out)
        r = conn.getresponse()
        hdrs: dict[str, list[str]] = {}
        for k, v in r.getheaders():
            hdrs.setdefault(k.lower(), []).append(v)
        body, trunc = "", False
        ctype = (hdrs.get("content-type") or [""])[0].lower()
        if not ctype or any(t in ctype for t in TEXT_TYPES):
            raw = r.read(MAX_BODY + 1)
            trunc = len(raw) > MAX_BODY
            body = raw[:MAX_BODY].decode("utf-8", "replace")
        return r.status, hdrs, body, trunc
    except (OSError, http.client.HTTPException) as e:
        raise WebCheckError(f"요청 실패: {e}") from None
    finally:
        conn.close()


def fetch(url: str, allow_private: bool = False, timeout: float = 10.0, verify_tls: bool = True, probe: bool = True, session_headers: dict | None = None) -> dict:
    """URL 에 GET(리디렉션 최대 3번 추적) + 선택적 이상 입력 GET 1회. 반환: {url, final_url, status, https, headers{소문자: [값…]}, redirects[],
    tls_verified, body, body_truncated, probe{status, headers, body, url}|None, requests}. `requests` 는 실제로 보낸 요청 수(리디렉션 포함)."""
    redirects: list[str] = []
    cur = url
    n = 0
    origin = urllib.parse.urlsplit(url)
    for _ in range(MAX_REDIRECTS + 1):
        u = urllib.parse.urlsplit(cur)
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        # 세션(쿠키·헤더)은 처음 요청한 출처(스킴·호스트·포트)에만 보낸다: 리디렉션이 다른 호스트로 가면 세션을 빼고 요청한다
        same = (u.scheme, u.hostname, u.port or (443 if u.scheme == "https" else 80)) == (origin.scheme, origin.hostname, origin.port or (443 if origin.scheme == "https" else 80))
        sess = session_headers if same else None
        status, hdrs, body, trunc = _once(u, path, allow_private, timeout, verify_tls, sess)
        n += 1
        loc = (hdrs.get("location") or [None])[0]
        if status in (301, 302, 303, 307, 308) and loc:
            redirects.append(f"{status} {cur} -> {loc}")
            cur = urllib.parse.urljoin(cur, loc)
            continue
        res = {"url": url, "final_url": cur, "status": status, "https": u.scheme == "https", "headers": hdrs, "redirects": redirects, "tls_verified": verify_tls,
               "body": body, "body_truncated": trunc, "probe": None}
        if probe:
            pq = (u.query + "&" if u.query else "") + PROBE_QUERY
            ps, ph, pb, _t = _once(u, (u.path or "/") + "?" + pq, allow_private, timeout, verify_tls, sess)
            n += 1
            res["probe"] = {"status": ps, "headers": ph, "body": pb, "url": f"{u.scheme}://{u.netloc}{(u.path or '/')}?{pq}"}
        res["requests"] = n
        return res
    raise WebCheckError(f"리디렉션이 {MAX_REDIRECTS}번을 넘는다")


def _f(rule, severity, msg, src):
    return {"rule": rule, "severity": severity, "message": msg, "source": src}


_TAG = re.compile(r"<(script|link)\b([^>]*)>", re.I)
_ATTR_SRC = re.compile(r"""\b(?:src|href)\s*=\s*["']?([^"'\s>]+)""", re.I)
TRACE_PATTERNS = webrules.TRACE_PATTERNS      # 이전 이름 호환(규칙은 webrules.py 로 옮겼다)


def _is_local(host: str | None) -> bool:
    if not host:
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _body_findings(resp: dict, body: str) -> list[dict]:
    """본문 규칙(A08 SRI, A04 일부: 혼합 콘텐츠·HTTP 비밀번호 폼). 정규식 기반이라 동적으로 삽입되는 스크립트는 못 본다."""
    out = []
    final = urllib.parse.urlsplit(resp["final_url"])
    miss = []
    for m in _TAG.finditer(body):
        kind, attrs = m.group(1).lower(), m.group(2)
        if kind == "link" and not re.search(r"""rel\s*=\s*["']?stylesheet""", attrs, re.I):
            continue
        sm = _ATTR_SRC.search(attrs)
        if not sm:
            continue
        ref = sm.group(1)
        host = urllib.parse.urlsplit(urllib.parse.urljoin(resp["final_url"], ref)).hostname
        external = ref.startswith(("http://", "https://", "//")) and host and host != final.hostname
        if external and not re.search(r"\bintegrity\s*=", attrs, re.I):
            miss.append(host)
        if resp["https"] and ref.lower().startswith("http://") and kind == "script":
            out.append(_f("web_mixed_content", "warn", f"HTTPS 페이지가 HTTP 로 스크립트를 불러온다: {host}", "OWASP 전송 보안(A04 일부)"))
    if miss:
        out.append(_f("web_sri_missing", "warn", f"외부 스크립트·스타일 {len(miss)}개에 SRI(integrity) 없음: {', '.join(sorted(set(miss))[:3])}", "OWASP A08 무결성"))
    if re.search(r"""<input\b[^>]*type\s*=\s*["']?password""", body, re.I) and not resp["https"] and not _is_local(final.hostname):
        out.append(_f("web_password_over_http", "warn", "비밀번호 입력란이 HTTPS 가 아닌 페이지에 있다", "OWASP A04 전송 중 암호화"))
    return out


def _probe_findings(pr: dict) -> list[dict]:
    """이상 입력 응답 규칙(A10): 스택 트레이스·SQL 오류·디버그 화면이 보이면 warn, 본문 노출 없이 5xx 만이면 info."""
    hit = webrules.error_leak(pr["status"], pr.get("body") or "")
    if hit and hit[1] == "warn":
        return [_f("web_error_leak", "warn", f"이상 입력에 {hit[0]} 가 응답 본문에 노출된다(상태 {pr['status']})", "OWASP A10 예외 처리")]
    if pr["status"] >= 500:
        return [_f("web_error_leak", "info", f"이상 입력에 서버 오류 {pr['status']} (본문 노출은 없음)", "OWASP A10 예외 처리")]
    return []


def _first_response_findings(resp: dict) -> list[dict]:
    """첫 응답에도 오류 노출·디렉터리 목록·CORS·CSP 규칙을 적용한다(11/14 보강: 이전에는 이상 입력 응답에만 오류 규칙을 적용해 놓쳤다)."""
    out = []
    body = resp.get("body") or ""
    hit = webrules.error_leak(resp["status"], body)
    if hit and hit[1] == "warn":
        out.append(_f("web_error_leak", "warn", f"응답 본문에 {hit[0]} 가 노출된다(상태 {resp['status']})", "OWASP A10 예외 처리"))
    ls = webrules.dir_listing(body)
    if ls:
        out.append(_f("web_dir_listing", "warn", f"디렉터리 목록이 공개돼 있다({len(ls['files'])}개 항목)", "OWASP A02 보안 설정"))
        if ls["sensitive"]:
            out.append(_f("web_sensitive_file", "warn", f"목록에 민감해 보이는 파일이 있다: {', '.join(ls['sensitive'][:5])}", "OWASP A02 보안 설정"))
    for msg, sev in webrules.cors_findings(resp["headers"]):
        out.append(_f("web_cors_wildcard", sev, msg, "OWASP A02 보안 설정(CORS)"))
    weak = webrules.csp_weak((resp["headers"].get("content-security-policy") or [""])[0])
    if weak:
        out.append(_f("web_csp_weak", "warn", weak, "OWASP A02 보안 설정(CSP)"))
    return out


def evaluate(resp: dict) -> dict:
    """응답 헤더 -> 판정. 반환: {decision, findings[], checked[]}. 헤더가 모두 있으면 pass, warn 수준이 있으면 warn(차단하지 않는다)."""
    h = resp["headers"]
    has = lambda n: n.lower() in h
    val = lambda n: (h.get(n.lower()) or [""])[0]
    out = []
    for name in CORE_HEADERS:
        if not has(name):
            out.append(_f("web_headers_core", "warn", f"{name} 없음", "OWASP Secure Headers"))
    if not has("x-frame-options") and "frame-ancestors" not in val("content-security-policy").lower():
        out.append(_f("web_headers_core", "warn", "프레임 삽입 방어 없음(X-Frame-Options 또는 CSP frame-ancestors)", "OWASP Secure Headers"))
    if has("x-content-type-options") and val("x-content-type-options").strip().lower() != "nosniff":
        out.append(_f("web_headers_core", "warn", f"X-Content-Type-Options 값이 nosniff 가 아니다: {val('x-content-type-options')[:40]}", "OWASP Secure Headers"))
    if resp["https"]:
        if not has("strict-transport-security"):
            out.append(_f("web_headers_hsts", "warn", "Strict-Transport-Security 없음(HTTPS 응답)", "OWASP Secure Headers"))
        else:
            m = re.search(r"max-age\s*=\s*(\d+)", val("strict-transport-security"), re.I)
            if not m:
                out.append(_f("web_headers_hsts", "warn", "Strict-Transport-Security 에 max-age 가 없다", "OWASP Secure Headers"))
            elif int(m.group(1)) < HSTS_MIN_AGE:
                out.append(_f("web_headers_hsts", "info", f"HSTS max-age {m.group(1)}초 < {HSTS_MIN_AGE}초(약 180일)", "제안 기준"))
    for name in EXTRA_HEADERS:
        if not has(name):
            out.append(_f("web_headers_extra", "info", f"{name} 없음", "OWASP Secure Headers"))
    for name in DEPRECATED_HEADERS:
        if has(name):
            out.append(_f("web_headers_deprecated", "info", f"사용 중단된 헤더 {name}", "OWASP Secure Headers"))
    # 버전 노출: 서버가 소프트웨어·버전을 알려 주면 공격자의 취약점 탐색을 돕는다(OWASP WSTG 정보 수집 항목의 취지)
    for name in ("server", "x-powered-by"):
        v = val(name)
        if v and re.search(r"\d+\.\d+", v):
            out.append(_f("web_info_leak", "info", f"{name} 헤더가 버전을 노출한다: {v[:60]}", "OWASP 정보 노출"))
    for c in h.get("set-cookie", []):
        name = c.split("=", 1)[0].strip()
        low = c.lower()
        miss = [a for a, ok in (("Secure", resp["https"] and "secure" in low or not resp["https"]), ("HttpOnly", "httponly" in low), ("SameSite", "samesite" in low)) if not ok]
        if miss:
            out.append(_f("web_cookie_flags", "warn", f"쿠키 {name[:30]} 에 {', '.join(miss)} 속성 없음", "OWASP 쿠키 속성"))
    body = resp.get("body") or ""
    if body:
        out += _body_findings(resp, body)
    out += _first_response_findings(resp)
    pr = resp.get("probe")
    if pr:
        out += _probe_findings(pr)
    if not resp["https"] and not resp["redirects"]:
        out.append(_f("web_https", "warn", "HTTPS 가 아닌 응답이다(HTTPS 로 리디렉션도 없음)", "OWASP 전송 보안"))
    decision = "warn" if any(f["severity"] == "warn" for f in out) else "pass"
    checked = ["headers", "cookies"] + (["body"] if "body" in resp else []) + (["error_probe"] if pr else [])
    return {"decision": decision, "findings": out, "status": resp["status"], "final_url": resp["final_url"], "redirects": resp["redirects"], "https": resp["https"],
            "checked": checked, "requests": resp.get("requests", 1)}


def markdown(res: dict) -> str:
    lines = [f"### 배포 URL 헤더 점검 — 판정 {res['decision'].upper()}", "",
             f"- 최종 URL `{res['final_url']}` (상태 {res['status']}, {'HTTPS' if res['https'] else 'HTTP'})"]
    if res["redirects"]:
        lines.append(f"- 리디렉션 {len(res['redirects'])}회")
    lines.append(f"- 보낸 요청 {res.get('requests', 1)}회(점검: {', '.join(res.get('checked', []))})")
    if not res["findings"]:
        lines.append("- 지적 없음")
    for f in sorted(res["findings"], key=lambda x: x["severity"] != "warn"):
        lines.append(f"- {'⚠️' if f['severity'] == 'warn' else 'ℹ️'} {f['message']} _(근거: {f['source']})_")
    lines += ["", "_헤더·본문 패턴만 본 것이며 CSP 정책의 적정성이나 앱 취약점 여부는 판단하지 않습니다. 요청 최대 2회의 결과입니다._"]
    return "\n".join(lines)
