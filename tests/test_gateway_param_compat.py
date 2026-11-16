"""다른 회사 모델이 거부하는 매개변수(max_tokens / temperature / metadata)를 배워서 맞춰 재시도(#143). 가짜 로컬 서버만 쓴다 — 실제 OpenAI/Anthropic 호출이 아니다."""
import json
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from arg import common as c

MSG_MAXTOK = "Unsupported parameter: 'max_tokens' is not supported with this model. Use 'max_completion_tokens' instead."
MSG_TEMP = "Unsupported value: 'temperature' does not support 0.0 with this model. Only the default (1) value is supported."
MSG_META = "Invalid type for 'metadata.tags': expected a string, but got an array instead."


class H(BaseHTTPRequestHandler):
    rules: dict = {}          # 모델 -> 거부할 매개변수 집합 {"max_tokens","temperature","metadata"}
    calls: list = []
    always_400: str | None = None

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        H.calls.append(body)
        if H.always_400:
            return self._send(400, {"error": {"message": H.always_400}})
        reject = H.rules.get(body["model"], set())
        for key, msg in (("max_tokens", MSG_MAXTOK), ("temperature", MSG_TEMP), ("metadata", MSG_META)):
            if key in reject and key in body:
                return self._send(400, {"error": {"message": msg}})
        self._send(200, {"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 5, "completion_tokens": 1}})


@pytest.fixture
def gw(monkeypatch):
    H.rules, H.calls, H.always_400 = {}, [], None
    c._LEARNED.clear()
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("ARG_GATEWAY_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("ARG_GATEWAY_KEY", "k")
    yield srv
    srv.shutdown()
    c._LEARNED.clear()


META = {"trace_name": "t", "tags": ["arg", "run"], "session_id": "s"}


def test_model_that_rejects_all_three_is_learned_once_then_called_directly(gw):
    H.rules["strict"] = {"max_tokens", "temperature", "metadata"}
    r = c.call_llm("strict", "hi", 0.0, 120, metadata=META)
    assert r["text"] == "ok" and r["prompt_tokens"] == 5
    assert len(H.calls) == 4                                          # 거부 3번 + 성공 1번
    last = H.calls[-1]
    assert "max_tokens" not in last and last["max_completion_tokens"] == 120 and "temperature" not in last and "metadata" not in last
    H.calls.clear()
    c.call_llm("strict", "hi again", 0.0, 120, metadata=META)
    assert len(H.calls) == 1                                          # 배운 뒤에는 처음부터 맞춰 보낸다


def test_learning_is_per_model_and_lenient_models_keep_full_parameters(gw):
    H.rules["strict"] = {"temperature"}
    c.call_llm("strict", "x", 0.0, 120)
    H.calls.clear()
    c.call_llm("lenient", "x", 0.0, 120, metadata=META)
    body = H.calls[0]
    assert len(H.calls) == 1 and body["temperature"] == 0.0 and body["max_tokens"] == 120 and body["metadata"] == META


def test_only_the_offending_parameter_is_changed(gw):
    H.rules["m"] = {"metadata"}
    c.call_llm("m", "x", 0.0, 120, metadata=META)
    last = H.calls[-1]
    assert "metadata" not in last and last["max_tokens"] == 120 and last["temperature"] == 0.0


def test_unrelated_400_is_raised_with_the_response_body_and_not_retried(gw):
    H.always_400 = "Invalid API key provided"
    with pytest.raises(urllib.error.HTTPError) as ei:
        c.call_llm("m", "x", 0.0, 120)
    assert "Invalid API key provided" in str(ei.value) and len(H.calls) == 1
    assert "Bearer" not in str(ei.value)                              # 오류 문구에 인증 헤더가 섞이지 않는다


def test_retries_are_bounded_when_the_server_keeps_complaining(gw):
    H.always_400 = "bad temperature, bad metadata, bad max_completion_tokens"
    with pytest.raises(urllib.error.HTTPError):
        c.call_llm("m", "x", 0.0, 120, metadata=META)
    assert len(H.calls) <= c._MAX_TWEAKS + 1                           # 무한 재시도 없음


def test_existing_behaviour_is_unchanged_for_accepting_servers(gw):
    r = c.call_llm("solar-mini4", "hi", 0.0, 50, metadata=META)
    assert r["text"] == "ok" and r["cost_header"] is None
    b = H.calls[0]
    assert b["temperature"] == 0.0 and b["max_tokens"] == 50 and b["metadata"] == META and "max_completion_tokens" not in b


def test_parallel_workers_all_succeed_even_when_another_thread_already_learned(monkeypatch):
    """11/3 실제 Claude 호출에서 드러난 경쟁 상태: 워커 2개가 동시에 옛 요청을 보내면, 한 워커가 배운 뒤 도착한 다른 워커의 400 은
    '이미 배운 조정'이라 재시도 없이 실패했다. 배운 조정이어도 다시 보내야 한다."""
    import time
    from http.server import ThreadingHTTPServer

    class Slow(H):
        def do_POST(self):
            time.sleep(0.15)                      # 모든 스레드의 첫 요청이 먼저 나가게 한다
            return super().do_POST()

    H.rules, H.calls, H.always_400 = {"strict": {"temperature"}}, [], None
    c._LEARNED.clear()

    class Srv(ThreadingHTTPServer):
        request_queue_size = 32                   # 기본 backlog 5 로는 동시 6 연결 중 하나가 macOS 에서 reset 된다(시험 서버 문제)
    srv = Srv(("127.0.0.1", 0), Slow)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("ARG_GATEWAY_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("ARG_GATEWAY_KEY", "k")
    out, errs = [], []

    def worker():
        try:
            out.append(c.call_llm("strict", "x", 0.0, 20)["text"])
        except Exception as e:                    # noqa: BLE001
            errs.append(repr(e))
    ts = [threading.Thread(target=worker) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    srv.shutdown()
    c._LEARNED.clear()
    assert errs == [] and out == ["ok"] * 6


def test_extra_body_env_adds_fields_without_overriding_core_ones(gw, monkeypatch):
    """OpenAI 추론 모델의 reasoning_effort 같은 필드를 ARG_EXTRA_BODY(JSON)로 넘긴다. model/messages 같은 핵심 필드는 덮어쓰지 않는다."""
    monkeypatch.setenv("ARG_EXTRA_BODY", json.dumps({"reasoning_effort": "low", "model": "evil", "max_tokens": 1}))
    c.call_llm("m", "x", 0.0, 120)
    b = H.calls[-1]
    assert b["reasoning_effort"] == "low" and b["model"] == "m" and b["max_tokens"] == 120


def test_extra_body_env_must_be_a_json_object(gw, monkeypatch):
    for bad in ("not json", "[1, 2]", '"str"'):
        monkeypatch.setenv("ARG_EXTRA_BODY", bad)
        with pytest.raises(ValueError, match="JSON 객체"):
            c.call_llm("m", "x", 0.0, 120)
