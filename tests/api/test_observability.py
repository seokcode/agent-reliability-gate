"""관측 프록시(#96/#49): 웹이 Prometheus 를 직접 보지 않고 ARG API 고정 패널만 질의한다.

Prometheus 는 가짜 AsyncClient 로 대체한다(실제 네트워크 없음). 검증: 미구성 503, 인증 필요, 패널 화이트리스트,
range 검증, 그리고 정상 응답이 시리즈로 정규화되는지.
"""
from __future__ import annotations

import json

import httpx
import pytest

from .conftest import hdr


def _fake_range_response(payload):
    class _Resp:
        status_code = 200
        def json(self):
            return payload
    class _Client:
        def __init__(self, *a, **k): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, params=None):
            return _Resp()
    return _Client


PROM_OK = {
    "status": "success",
    "data": {"resultType": "matrix", "result": [
        {"metric": {"route": "/v1/projects"}, "values": [[1000.0, "0.5"], [1030.0, "0.7"]]},
        {"metric": {"route": "/v1/runs"}, "values": [[1000.0, "0.1"]]},
    ]},
}


def test_panels_catalog_reports_configured_flag(api, project, monkeypatch):
    # 기본(Settings.prometheus_url 비어 있음) → configured=false 지만 목록은 준다
    r = api.get("/v1/observability/panels", headers=hdr("bob"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["configured"] is False
    assert any(p["id"] == "request_rate" for p in body["panels"])
    assert "1h" in body["ranges"]


def test_panel_requires_auth(api, project):
    assert api.get("/v1/observability/panels/request_rate").status_code == 401


def test_panel_503_when_prometheus_unconfigured(api, project):
    r = api.get("/v1/observability/panels/request_rate", headers=hdr("bob"))
    assert r.status_code == 503


def test_unknown_panel_404(api, project, monkeypatch):
    api.app.state.settings = _with_prom(api)
    assert api.get("/v1/observability/panels/nope", headers=hdr("bob")).status_code == 404


def test_bad_range_422(api, project):
    api.app.state.settings = _with_prom(api)
    assert api.get("/v1/observability/panels/request_rate?range=99y", headers=hdr("bob")).status_code == 422


def test_panel_returns_normalized_series(api, project, monkeypatch):
    api.app.state.settings = _with_prom(api)
    monkeypatch.setattr(httpx, "AsyncClient", _fake_range_response(PROM_OK))
    r = api.get("/v1/observability/panels/request_rate?range=1h", headers=hdr("bob"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["panel"] == "request_rate" and body["unit"] == "rps"
    labels = {s["label"] for s in body["series"]}
    assert labels == {"/v1/projects", "/v1/runs"}
    pts = body["series"][0]["points"]
    assert pts and len(pts[0]) == 2 and isinstance(pts[0][0], float)


def test_prometheus_error_maps_to_502(api, project, monkeypatch):
    api.app.state.settings = _with_prom(api)

    class _Boom:
        def __init__(self, *a, **k): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, params=None):
            raise httpx.ConnectError("refused")
    monkeypatch.setattr(httpx, "AsyncClient", _Boom)
    assert api.get("/v1/observability/panels/request_rate", headers=hdr("bob")).status_code == 502


def _with_prom(api):
    """현재 Settings 를 복제해 prometheus_url 만 채운다(frozen dataclass)."""
    import dataclasses
    return dataclasses.replace(api.app.state.settings, prometheus_url="http://prom.test:9090")
