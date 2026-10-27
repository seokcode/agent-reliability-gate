"""모델 게이트웨이 호출 계약 시험(#23): '모델은 alias 문자열이고 게이트웨이는 OpenAI 호환 chat completions 를 말한다'는 가정을 고정한다.
가짜 로컬 HTTP 서버만 쓴다(모델·외부 네트워크 호출 없음). LiteLLM 전용 헤더(비용·call id)와 /model/info 가 없는 게이트웨이에서도
호출이 되고, 비용은 0 이 아니라 '알 수 없음'(None)이 되는지 확인한다. 실제 다른 provider 모델을 호출해 본 시험이 아니다."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from arg import common as c
from arg.adapters.model_gateway import HttpModelGateway, NullModelGateway


class Handler(BaseHTTPRequestHandler):
    server_version = "fake-gateway"
    calls: list = []
    extra_headers: dict = {}
    model_info: dict | None = None
    fail_times = 0

    def log_message(self, *a):          # 시험 출력을 조용히
        pass

    def _json(self, code, body, headers=None):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        Handler.calls.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
        if self.path != "/v1/chat/completions":
            return self._json(404, {"error": "not found"})
        if Handler.fail_times > 0:
            Handler.fail_times -= 1
            return self._json(503, {"error": "busy"})
        self._json(200, {"choices": [{"message": {"content": f"echo:{body['model']}"}}], "usage": {"prompt_tokens": 7, "completion_tokens": 3}},
                   Handler.extra_headers)

    def do_GET(self):
        Handler.calls.append({"path": self.path})
        if self.path == "/model/info" and Handler.model_info is not None:
            return self._json(200, Handler.model_info)
        if self.path == "/health/liveliness":
            return self._json(200, "I'm alive!")
        self._json(404, {"error": "not found"})


@pytest.fixture
def gateway(monkeypatch):
    Handler.calls, Handler.extra_headers, Handler.model_info, Handler.fail_times = [], {}, None, 0
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    monkeypatch.setenv("ARG_GATEWAY_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("ARG_GATEWAY_KEY", "gateway-key-for-test")
    c._price_cache.clear()
    yield srv
    srv.shutdown()
    c._price_cache.clear()


def test_any_alias_is_passed_through_and_non_litellm_gateway_yields_unknown_cost(gateway):
    for alias in ("solar-mini4", "some-other-provider-model", "team/custom-alias"):
        out = c.call_llm(alias, "프롬프트", metadata={"trace_name": "t"})
        assert out["text"] == f"echo:{alias}" and out["prompt_tokens"] == 7 and out["completion_tokens"] == 3
        assert out["cost_header"] is None and out["litellm_call_id"] is None          # 헤더가 없으면 0 이 아니라 None(모름)
        assert out["latency_ms"] >= 0
    sent = [x for x in Handler.calls if x["path"] == "/v1/chat/completions"]
    assert [x["body"]["model"] for x in sent] == ["solar-mini4", "some-other-provider-model", "team/custom-alias"]    # alias 를 그대로 보낸다(provider 하드코딩 없음)
    assert all(x["auth"] == "Bearer gateway-key-for-test" for x in sent)                # ARG 가 쥔 키는 게이트웨이 키 하나뿐


def test_litellm_style_cost_header_is_used_when_the_gateway_provides_it(gateway):
    Handler.extra_headers = {"x-litellm-response-cost": "0.00042", "x-litellm-call-id": "call-123"}
    out = c.call_llm("solar-pro4", "p")
    assert out["cost_header"] == pytest.approx(0.00042) and out["litellm_call_id"] == "call-123"


def test_price_registration_is_unknown_not_free_when_gateway_has_no_registry(gateway):
    assert c.price_registered("anything") is False                  # /model/info 가 404 → 가격 미등록(= 비용을 모름)
    assert HttpModelGateway().price_registered("anything") is False


def test_price_registration_reads_per_alias_prices_from_model_info(gateway):
    Handler.model_info = {"data": [
        {"model_name": "priced", "model_info": {"input_cost_per_token": 1e-6, "output_cost_per_token": 2e-6}},
        {"model_name": "unpriced", "model_info": {}},
        {"model_name": "zero", "model_info": {"input_cost_per_token": 0, "output_cost_per_token": 0}},        # 0 으로 등록된 것은 '가격 등록'으로 보지 않는다
    ]}
    assert c.price_registered("priced") is True
    assert c.price_registered("unpriced") is False and c.price_registered("zero") is False and c.price_registered("missing") is False


def test_transient_gateway_errors_are_retried(gateway, monkeypatch):
    monkeypatch.setattr(c.time, "sleep", lambda s: None)
    Handler.fail_times = 2
    assert c.call_llm("m", "p")["text"] == "echo:m"
    assert len([x for x in Handler.calls if x["path"] == "/v1/chat/completions"]) == 3


def test_gateway_adapter_reports_health_and_degrades_when_unconfigured(gateway, monkeypatch):
    g = HttpModelGateway()
    assert g.configured and g.healthy()
    monkeypatch.setenv("ARG_GATEWAY_URL", "")
    off = HttpModelGateway(base_url="")
    assert off.configured is False and off.healthy() is False and off.price_registered("x") is False
    assert NullModelGateway().configured is False


def test_legacy_env_names_are_read_as_deprecated_aliases_and_new_names_win(monkeypatch):
    """#81 Stage B: 새 이름(ARG_GATEWAY_*, ARG_TRACE_*)이 권장이고, 예전 이름(LITELLM_*, LANGFUSE_*)도 계속 읽힌다."""
    for new, old in c.ENV_ALIASES.items():
        monkeypatch.delenv(new, raising=False)
        monkeypatch.setenv(old, "legacy-value")
        assert c.cfg(new) == "legacy-value"                       # 예전 이름만 있어도 동작
        monkeypatch.setenv(new, "new-value")
        assert c.cfg(new) == "new-value"                          # 둘 다 있으면 새 이름이 이긴다
        monkeypatch.delenv(new)
        monkeypatch.setenv(old, "")
        assert c.cfg(new, "dflt") == ""                           # 예전 이름의 빈 값도 '설정됨'(게이트웨이 끄기 용도)
        monkeypatch.delenv(old)
        assert c.cfg(new, "dflt") == "dflt"
