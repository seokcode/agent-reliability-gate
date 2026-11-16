"""/readyz is the readiness probe (every 10 s, 3 s timeout). It must not do a slow upstream call each time:
a slow or unreachable model gateway would mark the API unready and take the service down."""
from __future__ import annotations

import time
import urllib.request

from arg.adapters import model_gateway as mg


class _Resp:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_health_is_cached_between_probes(monkeypatch):
    calls = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout: calls.append((url, timeout)) or _Resp())
    clock = [1000.0]
    gw = mg.HttpModelGateway("https://gw.example.test", clock=lambda: clock[0])
    assert gw.healthy() is True and gw.healthy() is True
    assert len(calls) == 1                                    # second probe served from cache
    clock[0] += mg.HEALTH_TTL_S + 1
    gw.healthy()
    assert len(calls) == 2                                    # refreshed after the TTL
    assert all(t <= mg.HEALTH_TIMEOUT_S < 3 for _u, t in calls)   # well under the probe's 3 s timeout


def test_failure_is_cached_too(monkeypatch):
    calls = []

    def boom(url, timeout):
        calls.append(url)
        raise OSError("connection refused")
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    gw = mg.HttpModelGateway("https://gw.example.test", clock=lambda: 5.0)
    assert gw.healthy() is False and gw.healthy() is False and len(calls) == 1


def test_unconfigured_gateway_never_calls_out(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no call expected")))
    assert mg.HttpModelGateway("").healthy() is False


def test_readyz_stays_fast_when_gateway_hangs(monkeypatch):
    def slow(url, timeout):
        time.sleep(min(timeout, 5))
        raise OSError("timeout")
    monkeypatch.setattr(urllib.request, "urlopen", slow)
    gw = mg.HttpModelGateway("https://gw.example.test")
    t0 = time.monotonic()
    gw.healthy()
    first = time.monotonic() - t0
    t0 = time.monotonic()
    gw.healthy()
    assert first < 3 and time.monotonic() - t0 < 0.05


# ---- #45: gateways without LiteLLM's /health/liveliness (e.g. Upstage direct) -------------------------------
import urllib.error

import pytest


def _http_error(url, code):
    return urllib.error.HTTPError(url, code, "x", {}, None)


@pytest.mark.parametrize("models_code,expected", [(200, True), (401, True), (503, False)])
def test_openai_compatible_gateway_without_liveliness_uses_models_endpoint(monkeypatch, models_code, expected):
    seen = []

    def fake(url, timeout):
        seen.append(url)
        if url.endswith("/health/liveliness"):
            raise _http_error(url, 404)
        if models_code == 200:
            return _Resp()
        raise _http_error(url, models_code)
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    gw = mg.HttpModelGateway("https://api.example.test", clock=lambda: 1.0)
    assert gw.healthy() is expected
    assert seen == ["https://api.example.test/health/liveliness", "https://api.example.test/v1/models"]


def test_liveliness_server_error_does_not_fall_back(monkeypatch):
    seen = []

    def fake(url, timeout):
        seen.append(url)
        raise _http_error(url, 500)
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert mg.HttpModelGateway("https://gw.example.test", clock=lambda: 1.0).healthy() is False
    assert len(seen) == 1
