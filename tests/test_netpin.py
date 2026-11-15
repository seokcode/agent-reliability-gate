"""#182: DNS rebinding. The address that passed the private-address check must be the address we connect to."""
import ipaddress
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from arg import netpin
from arg import webcheck as wc
from arg import webprobe as wp


@pytest.fixture
def local_server():
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("X-Seen-Host", self.headers.get("Host", ""))
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_port
    srv.shutdown()


def _rebinding_dns(monkeypatch, answers):
    """Fake resolver: the name resolves to answers[0], then answers[1], ... IP literals resolve to themselves."""
    real = socket.getaddrinfo
    calls = []

    def fake(host, port, *a, **k):
        try:
            ipaddress.ip_address(host)
            return real(host, port, *a, **k)
        except ValueError:
            ip = answers[min(len(calls), len(answers) - 1)]
            calls.append(ip)
            fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
            return [(fam, socket.SOCK_STREAM, 6, "", (ip, port or 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)
    return calls


def test_webcheck_connects_to_the_validated_address_not_a_second_lookup(monkeypatch, local_server):
    # First lookup: the local server (allowed with allow_private). A second lookup would return an unroutable
    # address; if the connection re-resolved the name the request would fail or go elsewhere.
    calls = _rebinding_dns(monkeypatch, ["127.0.0.1", "10.255.255.1"])
    res = wc.fetch(f"http://rebind.example.test:{local_server}/", allow_private=True, probe=False, timeout=3)
    assert res["status"] == 200
    assert calls == ["127.0.0.1"]                                  # resolved exactly once
    assert res["headers"]["x-seen-host"] == [f"rebind.example.test:{local_server}"]   # Host header keeps the name


def test_webcheck_blocks_when_the_name_points_to_private_space(monkeypatch):
    _rebinding_dns(monkeypatch, ["10.0.0.5"])
    with pytest.raises(wc.WebCheckError, match="사설"):
        wc.fetch("http://rebind.example.test/", probe=False)


@pytest.mark.parametrize("ip", ["100.64.1.1", "169.254.169.254", "::ffff:10.0.0.1", "0.0.0.0", "fc00::1",
                                "64:ff9b::a00:1", "::7f00:1", "2002:7f00:1::", "198.18.0.1", "192.0.0.8", "255.255.255.255", "::"])
def test_non_public_addresses_are_blocked(ip):
    assert netpin.is_blocked(ipaddress.ip_address(ip))


@pytest.mark.parametrize("ip", ["93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946"])
def test_public_addresses_are_allowed(ip):
    assert not netpin.is_blocked(ipaddress.ip_address(ip))


def test_webprobe_pins_the_address_checked_during_authorization(monkeypatch, local_server):
    calls = _rebinding_dns(monkeypatch, ["127.0.0.1", "93.184.216.34"])   # private at authorization, public afterwards
    auth = wp.authorize(f"http://rebind.example.test:{local_server}/", i_own_this_target=True)
    assert auth["public"] is False and auth["ips"] == ["127.0.0.1"]
    p = wp._Prober(f"http://rebind.example.test:{local_server}/", max_requests=2, interval=0, timeout=3, pin_ips=auth["ips"])
    status, _h, _b = p.req("GET", "/")
    assert status == 200
    assert calls == ["127.0.0.1"]                                  # the probe never re-resolved to the public address


def test_falls_back_to_the_next_validated_address_only(monkeypatch, local_server):
    # Two validated addresses: the first refuses connections, the second is the server. No re-resolution.
    real = socket.getaddrinfo
    calls = []

    def fake(host, port, *a, **k):
        try:
            ipaddress.ip_address(host)
            return real(host, port, *a, **k)
        except ValueError:
            calls.append(host)
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.2", 0)),
                    (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0))]
    monkeypatch.setattr(socket, "getaddrinfo", fake)
    res = wc.fetch(f"http://multi.example.test:{local_server}/", allow_private=True, probe=False, timeout=3)
    assert res["status"] == 200 and calls == ["multi.example.test"]


def test_webprobe_authorization_classes_are_unchanged():
    # Only private/loopback/link-local may be authorised by --i-own-this-target alone; CGNAT stays "public".
    assert wp._is_private(ipaddress.ip_address("10.0.0.1")) and wp._is_private(ipaddress.ip_address("::ffff:127.0.0.1"))
    assert not wp._is_private(ipaddress.ip_address("100.64.1.1"))
