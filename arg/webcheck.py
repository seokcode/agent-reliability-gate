"""배포된 URL 의 **응답 헤더**를 점검한다(T1 결정적 규칙, 모델 호출 없음). 설정 파일 규칙(`infra_rules.web_headers_*`)과 같은 기준(OWASP Secure Headers Project)을
실제로 나가는 응답에 적용한다 — 설정 파일에는 있어도 프록시·CDN 에서 사라지거나, 설정 파일에 없어도 앞단이 붙이는 경우를 잡는다.

안전: 사용자가 지정한 URL 하나에 GET 한 번만 보낸다(본문은 읽지 않는다). http/https 만, 리디렉션은 최대 3번(같은 규칙으로 추적), 타임아웃 있음.
기본으로 사설·루프백 주소는 막는다(`allow_private=False`) — CI 러너가 내부망을 긁는 도구가 되지 않게. 로컬 시험은 `--allow-private`.
한계: 헤더 존재·형식만 본다(CSP 정책 내용의 적정성은 판단하지 않는다). 한 번의 요청이라 경로별·인증 후 응답의 차이는 보지 못한다. 서버 시각·캐시에 따라 달라질 수 있다."""
from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
import urllib.parse

from .infra_rules import CORE_HEADERS, DEPRECATED_HEADERS, EXTRA_HEADERS

MAX_REDIRECTS = 3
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


def fetch(url: str, allow_private: bool = False, timeout: float = 10.0, verify_tls: bool = True) -> dict:
    """URL 에 GET 한 번(본문 안 읽음). 반환: {url, final_url, status, https, headers{소문자: [값…]}, redirects[], tls_verified}."""
    redirects: list[str] = []
    cur = url
    for _ in range(MAX_REDIRECTS + 1):
        u = urllib.parse.urlsplit(cur)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise WebCheckError("http/https URL 만 지원한다")
        _check_host(u.hostname, allow_private)
        port = u.port or (443 if u.scheme == "https" else 80)
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        ctx = None
        if u.scheme == "https":
            ctx = ssl.create_default_context()
            if not verify_tls:
                ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        conn = (http.client.HTTPSConnection(u.hostname, port, timeout=timeout, context=ctx) if ctx else http.client.HTTPConnection(u.hostname, port, timeout=timeout))
        try:
            conn.request("GET", path, headers={"User-Agent": "arg-web-check/0", "Accept": "text/html,*/*", "Connection": "close"})
            r = conn.getresponse()
            hdrs: dict[str, list[str]] = {}
            for k, v in r.getheaders():
                hdrs.setdefault(k.lower(), []).append(v)
            status = r.status
        except (OSError, http.client.HTTPException) as e:
            raise WebCheckError(f"요청 실패: {e}") from None
        finally:
            conn.close()
        loc = (hdrs.get("location") or [None])[0]
        if status in (301, 302, 303, 307, 308) and loc:
            redirects.append(f"{status} {cur} -> {loc}")
            cur = urllib.parse.urljoin(cur, loc)
            continue
        return {"url": url, "final_url": cur, "status": status, "https": u.scheme == "https", "headers": hdrs, "redirects": redirects, "tls_verified": verify_tls}
    raise WebCheckError(f"리디렉션이 {MAX_REDIRECTS}번을 넘는다")


def _f(rule, severity, msg, src):
    return {"rule": rule, "severity": severity, "message": msg, "source": src}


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
    if not resp["https"] and not resp["redirects"]:
        out.append(_f("web_https", "warn", "HTTPS 가 아닌 응답이다(HTTPS 로 리디렉션도 없음)", "OWASP 전송 보안"))
    decision = "warn" if any(f["severity"] == "warn" for f in out) else "pass"
    return {"decision": decision, "findings": out, "status": resp["status"], "final_url": resp["final_url"], "redirects": resp["redirects"], "https": resp["https"]}


def markdown(res: dict) -> str:
    lines = [f"### 배포 URL 헤더 점검 — 판정 {res['decision'].upper()}", "",
             f"- 최종 URL `{res['final_url']}` (상태 {res['status']}, {'HTTPS' if res['https'] else 'HTTP'})"]
    if res["redirects"]:
        lines.append(f"- 리디렉션 {len(res['redirects'])}회")
    if not res["findings"]:
        lines.append("- 지적 없음")
    for f in sorted(res["findings"], key=lambda x: x["severity"] != "warn"):
        lines.append(f"- {'⚠️' if f['severity'] == 'warn' else 'ℹ️'} {f['message']} _(근거: {f['source']})_")
    lines += ["", "_헤더의 존재·형식만 본 것이며 CSP 정책의 적정성이나 앱 취약점 여부는 판단하지 않습니다. 요청 한 번의 결과입니다._"]
    return "\n".join(lines)
