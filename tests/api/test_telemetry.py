"""P5 계측 시험: /metrics 라벨 cardinality, JSON 로그 형식, OTLP span 내용, 비밀값·본문이 telemetry 에 없는지."""
import io
import json
import logging

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from arg.adapters.model_gateway import NullModelGateway
from arg.adapters.trace_store import NullTraceStore
from arg.api import telemetry as tm
from arg.api.app import create_app
from arg.api.settings import Settings
from arg.db.session import make_session_factory
from fastapi.testclient import TestClient

from .conftest import _auth, hdr, load
from .test_api import make_dataset
from .test_run_lifecycle import submit


def build(engine, tmp_path, executor, **kw):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    t = tm.Telemetry(tracer_provider=provider, **kw)
    app = create_app(Settings(), make_session_factory(engine), _auth(tmp_path), executor, NullModelGateway(), NullTraceStore(), telemetry=t)
    return app, t, exporter


def test_metrics_use_route_templates_not_raw_paths(engine, tmp_path, executor):
    app, t, _ = build(engine, tmp_path, executor)
    with TestClient(app) as c:
        c.post("/v1/projects", json={"slug": "secret-proj-xyz", "name": "n"}, headers=hdr("admin"))
        c.get("/v1/projects/secret-proj-xyz/runs", headers=hdr("admin"))
        c.get("/no/such/path/123")
        body = c.get("/metrics").text
    assert 'route="/v1/projects/{slug}/runs"' in body
    assert "secret-proj-xyz" not in body and "/no/such/path/123" not in body        # 실제 값은 라벨이 되지 않는다
    assert 'route="unmatched"' in body and "arg_api_request_seconds_bucket" in body and "arg_build_info" in body


def test_run_and_decision_counters(engine, tmp_path, executor):
    app, t, _ = build(engine, tmp_path, executor)
    with TestClient(app) as api:
        assert api.post("/v1/projects", json={"slug": "p1", "name": "n"}, headers=hdr("admin")).status_code == 201
        for sub, role in (("alice", "evaluator"), ("carol", "approver")):
            api.post("/v1/projects/p1/members", json={"subject": sub, "role": role}, headers=hdr("admin"))
        ds = make_dataset(api)
        run = submit(api, ds)
        r = api.post(f"/v1/projects/p1/runs/{run['id']}/result", json={"status": "succeeded", "result": load("base.json")}, headers=hdr("alice"))
        assert r.status_code == 200
        run2 = submit(api, ds)
        api.post(f"/v1/projects/p1/runs/{run2['id']}/cancel", headers=hdr("alice"))
        run3 = submit(api, ds)
        executor.state = "failed"
        api.get(f"/v1/projects/p1/runs/{run3['id']}", headers=hdr("alice"))                # reconcile → failed
        text = api.get("/metrics").text
    assert 'arg_eval_runs_total{status="succeeded"} 1.0' in text
    assert 'arg_eval_runs_total{status="cancelled"} 1.0' in text and 'arg_eval_runs_total{status="failed"} 1.0' in text
    assert 'arg_eval_run_seconds_count{status="succeeded"} 1.0' in text


def test_metrics_token_protects_endpoint(engine, tmp_path, executor):
    app, _, _ = build(engine, tmp_path, executor, metrics_token="scrape-secret-9999")
    with TestClient(app) as c:
        assert c.get("/metrics").status_code == 401
        assert c.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert c.get("/metrics", headers={"Authorization": "Bearer scrape-secret-9999"}).status_code == 200


def test_spans_have_route_template_and_no_secrets(engine, tmp_path, executor):
    app, _, exporter = build(engine, tmp_path, executor)
    with TestClient(app) as c:
        c.get("/v1/projects/p1/runs?q=sk-abcdef123456", headers=hdr("admin"))
        c.get("/healthz", headers={"X-Request-Id": "req-1"})
    spans = exporter.get_finished_spans()
    names = {s.name for s in spans}
    assert "GET /v1/projects/{slug}/runs" in names and "GET /healthz" in names
    blob = json.dumps([{"n": s.name, "a": dict(s.attributes)} for s in spans])
    for forbidden in ("sk-abcdef123456", "Bearer", "root", "alice"):          # 쿼리 문자열·토큰·subject 는 span 에 없다
        assert forbidden not in blob
    healthz = next(s for s in spans if s.name == "GET /healthz")
    assert healthz.attributes["http.response.status_code"] == 200 and healthz.kind.name == "SERVER"


def test_json_logs_are_structured_and_scrubbed(engine, tmp_path, executor):
    buf = io.StringIO()
    tm.setup_logging(stream=buf)
    app, _, _ = build(engine, tmp_path, executor)
    # create_app 이 setup_logging 을 다시 부르므로, 그 뒤에 우리 스트림으로 바꾼다
    tm.setup_logging(stream=buf)
    with TestClient(app) as c:
        r = c.get("/healthz", headers={"X-Request-Id": "req-abc"})
        assert r.headers["x-request-id"] == "req-abc"
        c.get("/v1/projects/p1/runs?token=sk-leak123456", headers={"Authorization": "Bearer top-secret-token"})
        bad = c.get("/healthz", headers={"X-Request-Id": "bad id with spaces!"})
        assert bad.headers["x-request-id"] != "bad id with spaces!"                 # 형식이 다르면 새로 만든다
    lines = [json.loads(x) for x in buf.getvalue().splitlines() if x.strip()]
    assert lines and all({"ts", "level", "msg"} <= set(l) for l in lines)
    first = next(l for l in lines if l.get("request_id") == "req-abc")
    assert first["route"] == "/healthz" and first["status"] == 200 and isinstance(first["duration_ms"], float)
    raw = buf.getvalue()
    for forbidden in ("sk-leak123456", "top-secret-token", "Bearer"):
        assert forbidden not in raw


def test_scrub_masks_token_shaped_strings():
    assert "sk-abc12345678" not in tm.scrub("키 sk-abc12345678 노출")
    assert "hunter2" not in tm.scrub("password=hunter2")
    assert tm.scrub("Authorization: Bearer abcdef123456") .count("abcdef123456") == 0


def test_otlp_provider_only_when_endpoint_set(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", raising=False)
    assert tm.tracer_provider_from_env() is None
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:1")           # 닿지 않는 주소여도 만들기는 성공해야 한다
    p = tm.tracer_provider_from_env()
    assert p is not None
    p.shutdown()


def test_decision_counter_has_mode_label():
    """#348: observe 의 fail 과 실제 차단을 알람에서 구분한다. DB 가 없어도 도는 단위 시험."""
    from prometheus_client import CollectorRegistry, generate_latest
    t = tm.Telemetry(registry=CollectorRegistry(), metrics_token="")
    t.decision("fail", "observe")
    t.decision("fail")
    t.decision("pass", "weird")
    text = generate_latest(t.registry).decode()
    assert 'arg_gate_decisions_total{decision="fail",mode="observe"} 1.0' in text
    assert 'arg_gate_decisions_total{decision="fail",mode="enforce"} 1.0' in text
    assert 'arg_gate_decisions_total{decision="pass",mode="enforce"} 1.0' in text
