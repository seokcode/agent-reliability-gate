"""Resolve once, check, then connect to exactly that address (#182, DNS rebinding).

`http.client.HTTPConnection(host)` resolves the name again when it connects, so a name that
passed a private-address check can point somewhere else by then. `pinned_connection` connects
to the already-checked IP while keeping the original host name for the Host header, TLS SNI and
certificate verification.
"""
from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl

Address = ipaddress.IPv4Address | ipaddress.IPv6Address


def normalize(ip: Address) -> Address:
    """IPv4-mapped IPv6 (::ffff:10.0.0.1) is judged as the IPv4 address it carries."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def is_blocked(ip: Address) -> bool:
    """True for anything that is not a public unicast address: private, loopback, link-local
    (incl. cloud metadata 169.254.169.254), CGNAT 100.64/10, unique-local, reserved, multicast."""
    ip = normalize(ip)
    return not ip.is_global or ip.is_multicast


def resolve(host: str) -> list[Address]:
    """All addresses for host (raises OSError when the name does not resolve)."""
    return [normalize(ipaddress.ip_address(info[4][0].split("%")[0])) for info in socket.getaddrinfo(host, None)]


def pinned_connection(scheme: str, host: str, ip: str, port: int, timeout: float,
                      context: ssl.SSLContext | None = None) -> http.client.HTTPConnection:
    """HTTP(S) connection to `ip` that still presents `host` (Host header, SNI, certificate name)."""
    if scheme == "https":
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(host, port, timeout=timeout, context=context)
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)

    def _connect_to_pinned(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None, *args, **kwargs):
        return socket.create_connection((ip, address[1]), timeout, source_address)

    conn._create_connection = _connect_to_pinned   # used by HTTPConnection.connect(); HTTPS wraps it with SNI=host
    return conn
