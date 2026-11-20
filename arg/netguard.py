"""사용자가 입력한 URL 로 나가는 요청의 SSRF 방어(제공사 base URL, 웹훅 URL 등).

규칙
1. **https 만** 허용한다. (사설 게이트웨이를 써야 하면 관리자가 `allow_private` 에 호스트를 명시해 둔 것만 http·사설 주소를 허용한다.)
2. URL 에 계정 정보(`user:pass@`)가 있으면 거부한다.
3. 호스트를 **직접 해석**해 나온 모든 주소를 검사한다: 사설(10/8, 172.16/12, 192.168/16), 루프백, 링크 로컬(169.254/16, 클라우드 메타데이터 169.254.169.254 포함),
   CGNAT(100.64/10), 0.0.0.0/8, 멀티캐스트·예약·미지정, IPv6 의 같은 범위와 IPv4 매핑 주소. 하나라도 걸리면 거부한다.
4. **DNS 재바인딩 방어:** 검사한 바로 그 주소로 연결한다(요청 시점에 다시 이름으로 연결하지 않는다). TLS SNI·인증서 검증은 원래 호스트 이름으로 한다.
5. **리다이렉트를 따라가지 않는다**(3xx 는 오류).
6. 허용 도메인 목록(`allow_hosts`)이 주어지면 그 안의 호스트만 허용한다(종류별 고정 도메인: hooks.slack.com 등).
7. 응답 크기와 시간 상한을 둔다.
한계: 등록 시점과 호출 시점 사이에 DNS 가 바뀌면 호출 시점의 해석 결과를 다시 검사한다(매 호출 검사). 방화벽(NetworkPolicy)이 최후 방어선이며 이 모듈이 그것을 대체하지 않는다.
"""
from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
from typing import Callable
from urllib.parse import urlsplit

MAX_BODY = 1_000_000
CGNAT = ipaddress.ip_network("100.64.0.0/10")
ZERO = ipaddress.ip_network("0.0.0.0/8")


class UnsafeUrl(ValueError):
    pass


def is_blocked_ip(ip: str) -> bool:
    a = ipaddress.ip_address(ip)
    if a.version == 6 and a.ipv4_mapped is not None:
        a = a.ipv4_mapped
    if a.version == 6 and a.sixtofour is not None:       # 2002::/16 안에 숨은 IPv4
        a = a.sixtofour
    return bool(a.is_private or a.is_loopback or a.is_link_local or a.is_multicast or a.is_reserved or a.is_unspecified
                or (a.version == 4 and (a in CGNAT or a in ZERO)))


def _resolve(host: str, port: int, resolver) -> list[str]:
    try:
        ipaddress.ip_address(host)
        return [host]
    except ValueError:
        pass
    try:
        infos = resolver(host, port, type=socket.SOCK_STREAM)
    except OSError as e:
        raise UnsafeUrl(f"호스트를 해석하지 못했다: {host}") from e
    ips = []
    for info in infos:
        ip = info[4][0].split("%")[0]
        if ip not in ips:
            ips.append(ip)
    if not ips:
        raise UnsafeUrl(f"호스트를 해석하지 못했다: {host}")
    return ips


def validate_url(url: str, allow_hosts=None, allow_private=(), resolver=socket.getaddrinfo) -> dict:
    """URL 을 검사해 {scheme, host, port, target, ips} 를 돌려준다. 안전하지 않으면 UnsafeUrl."""
    if not isinstance(url, str) or not url.strip():
        raise UnsafeUrl("URL 이 비어 있다")
    sp = urlsplit(url.strip())
    if sp.username is not None or sp.password is not None:
        raise UnsafeUrl("URL 에 계정 정보를 넣을 수 없다")
    host = (sp.hostname or "").lower().rstrip(".")
    if not host:
        raise UnsafeUrl("호스트가 없다")
    private_ok = host in {h.lower() for h in allow_private}
    if sp.scheme != "https" and not (private_ok and sp.scheme == "http"):
        raise UnsafeUrl("https 만 허용한다")
    if allow_hosts is not None and host not in {h.lower() for h in allow_hosts}:
        raise UnsafeUrl(f"허용된 도메인이 아니다: {host}")
    try:
        port = sp.port or (443 if sp.scheme == "https" else 80)
    except ValueError:
        raise UnsafeUrl("포트가 올바르지 않다") from None
    ips = _resolve(host, port, resolver)
    if not private_ok:
        bad = [ip for ip in ips if is_blocked_ip(ip)]
        if bad:
            raise UnsafeUrl(f"사설·루프백·링크 로컬·메타데이터 등 허용되지 않은 주소로 해석된다: {bad[0]}")
    target = (sp.path or "/") + (("?" + sp.query) if sp.query else "")
    return {"scheme": sp.scheme, "host": host, "port": port, "target": target, "ips": ips}


Opener = Callable[..., tuple]


def _real_open(scheme, ip, port, host, method, target, headers, body, timeout):
    if scheme == "https":
        ctx = ssl.create_default_context()

        class Conn(http.client.HTTPSConnection):
            def connect(self):                                   # 검사한 주소로 직접 연결하고 SNI·인증서는 원래 호스트로
                sock = socket.create_connection((ip, port), timeout)
                self.sock = ctx.wrap_socket(sock, server_hostname=host)
        conn = Conn(host, port, timeout=timeout)
    else:
        class PConn(http.client.HTTPConnection):
            def connect(self):
                self.sock = socket.create_connection((ip, port), timeout)
        conn = PConn(host, port, timeout=timeout)
    try:
        conn.request(method, target, body=body, headers=headers)
        r = conn.getresponse()
        data = r.read(MAX_BODY + 1)
        return r.status, {k.lower(): v for k, v in r.getheaders()}, data[:MAX_BODY]
    finally:
        conn.close()


def safe_request(method: str, url: str, headers: dict | None = None, body: bytes | None = None, timeout: float = 10.0,
                 allow_hosts=None, allow_private=(), resolver=socket.getaddrinfo, opener: Opener = _real_open) -> tuple[int, dict, bytes]:
    """검사를 통과한 주소로만 요청한다. 3xx 는 따라가지 않고 UnsafeUrl 로 알린다."""
    v = validate_url(url, allow_hosts, allow_private, resolver)
    h = {"Host": v["host"], **(headers or {})}
    last: Exception | None = None
    for ip in v["ips"]:
        try:
            status, rh, data = opener(v["scheme"], ip, v["port"], v["host"], method, v["target"], h, body, timeout)
        except (OSError, http.client.HTTPException) as e:        # 이 주소가 안 되면 다음 주소(모두 검사를 통과한 주소)
            last = e
            continue
        if 300 <= status < 400:
            raise UnsafeUrl("리다이렉트는 따라가지 않는다")
        return status, rh, data
    raise UnsafeUrl(f"연결하지 못했다: {type(last).__name__ if last else '주소 없음'}")
