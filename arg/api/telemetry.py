"""ARG API 계측: Prometheus metrics(`/metrics`), 구조화 JSON 로그, OpenTelemetry trace(OTLP).

원칙(계획서 P5)
- 라벨은 **낮은 cardinality**: 라우트 템플릿(`/v1/projects/{slug}/runs`, 실제 slug 가 아님), 메서드, 상태 코드, 결정·상태 enum.
  매칭되지 않는 경로는 `unmatched` 로 묶는다(임의 경로로 시계열이 폭발하지 않게).
- **프롬프트·응답 본문, 토큰, 요청 본문, 쿼리 문자열, 사용자 식별자(subject)는 어떤 telemetry 에도 넣지 않는다.**
  span·로그에는 메서드, 라우트 템플릿, 상태, 지연, project slug, run_id, trace_id, request_id 만 쓴다.
- OTLP 는 선택: OTEL_EXPORTER_OTLP_ENDPOINT 가 없으면 trace 는 꺼지고, 있어도 전송 실패가 요청 처리에 영향을 주지 않는다
  (BatchSpanProcessor 가 비동기로 보낸다). 인증 헤더는 표준 환경변수 OTEL_EXPORTER_OTLP_HEADERS 로만 주입한다.
- `/metrics` 는 클러스터 내부 scrape 용이다. 외부 ingress 로 노출하지 말고, 필요하면 ARG_METRICS_TOKEN 으로 Bearer 를 요구한다.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
import uuid

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge, Histogram, generate_latest

VERSION = "0.1.1"
REQ_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
SECRET_PATTERNS = [re.compile(p, re.I) for p in (r"bearer\s+[a-z0-9._~+/=-]{6,}", r"sk-[a-z0-9_-]{8,}", r"(token|password|secret|api[_-]?key)\s*[=:]\s*\S+")]
BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 300, 900, 3600)


def scrub(text: str) -> str:
    """로그 메시지에 실수로 섞인 토큰·키 형태 문자열을 가린다(방어선; 원칙은 애초에 넣지 않는 것)."""
    for rx in SECRET_PATTERNS:
        text = rx.sub("[redacted]", text)
    return text


class JsonFormatter(logging.Formatter):
    FIELDS = ("event", "method", "route", "status", "duration_ms", "project", "run_id", "request_id", "trace_id")

    def format(self, record: logging.LogRecord) -> str:
        out = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + f".{int(record.msecs):03d}Z",
               "level": record.levelname.lower(), "logger": record.name, "msg": scrub(record.getMessage())}
        for f in self.FIELDS:
            v = getattr(record, f, None)
            if v is not None:
                out[f] = v
        if record.exc_info:     # 예외는 유형만(메시지·스택에는 요청 값이 섞일 수 있다)
            out["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
        return json.dumps(out, ensure_ascii=False)


def setup_logging(level: str | None = None, stream=None) -> logging.Logger:
    logger = logging.getLogger("arg")
    logger.setLevel((level or os.environ.get("ARG_LOG_LEVEL", "INFO")).upper())
    logger.propagate = False
    for h in list(logger.handlers):
        logger.removeHandler(h)
    h = logging.StreamHandler(stream or sys.stdout)
    h.setFormatter(JsonFormatter())
    logger.addHandler(h)
    return logger


class Telemetry:
    def __init__(self, registry: CollectorRegistry | None = None, tracer_provider: TracerProvider | None = None, metrics_token: str | None = None):
        self.registry = registry or CollectorRegistry()
        self.metrics_token = metrics_token if metrics_token is not None else (os.environ.get("ARG_METRICS_TOKEN") or None)
        self.provider = tracer_provider
        self.tracer = (tracer_provider or trace.get_tracer_provider()).get_tracer("arg.api", VERSION)
        r = self.registry
        self.requests = Counter("arg_api_requests_total", "ARG API 요청 수", ["method", "route", "status"], registry=r)
        self.latency = Histogram("arg_api_request_seconds", "ARG API 요청 지연(초)", ["method", "route"], buckets=BUCKETS, registry=r)
        self.runs = Counter("arg_eval_runs_total", "끝난 평가 실행 수", ["status"], registry=r)
        self.run_seconds = Histogram("arg_eval_run_seconds", "평가 실행 시간(초)", ["status"], buckets=BUCKETS, registry=r)
        # mode 라벨(#348): observe 의 fail 과 실제 차단을 알람에서 구분한다. 값은 enforce|observe 둘뿐이라 카디널리티 부담이 없다
        self.decisions = Counter("arg_gate_decisions_total", "release 결정 수", ["decision", "mode"], registry=r)
        self.build = Gauge("arg_build_info", "빌드 정보", ["version"], registry=r)
        self.build.labels(version=VERSION).set(1)
        self.log = logging.getLogger("arg.access")

    # ----- 도메인 이벤트
    def run_done(self, status: str, seconds: float | None = None) -> None:
        self.runs.labels(status=status).inc()
        if seconds is not None and seconds >= 0:
            self.run_seconds.labels(status=status).observe(seconds)

    def decision(self, decision: str, mode: str = "enforce") -> None:
        self.decisions.labels(decision=decision, mode=mode if mode in ("enforce", "observe") else "enforce").inc()

    # ----- /metrics
    def exposition(self) -> tuple[bytes, str]:
        return generate_latest(self.registry), CONTENT_TYPE_LATEST

    def authorized(self, authorization_header: str) -> bool:
        if not self.metrics_token:
            return True
        scheme, _, tok = authorization_header.partition(" ")
        return scheme.lower() == "bearer" and tok.strip() == self.metrics_token


class TelemetryMiddleware:
    """순수 ASGI 미들웨어: 요청마다 metrics·로그·span 을 남긴다. 요청·응답 본문과 헤더 값은 읽지 않는다."""

    def __init__(self, app, telemetry: Telemetry):
        self.app, self.t = app, telemetry

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        method = scope["method"]
        rid = next((v.decode() for k, v in scope.get("headers", []) if k == b"x-request-id" and REQ_ID.match(v.decode("latin-1"))), None) or uuid.uuid4().hex
        status = {"code": 500}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                message.setdefault("headers", []).append((b"x-request-id", rid.encode()))
            await send(message)

        start = time.perf_counter()
        with self.t.tracer.start_as_current_span(f"{method} unmatched", kind=trace.SpanKind.SERVER) as span:
            try:
                await self.app(scope, receive, send_wrapper)
            finally:
                dur = time.perf_counter() - start
                route = getattr(scope.get("route"), "path", None) or "unmatched"
                params = scope.get("path_params") or {}
                project, run_id = params.get("slug"), params.get("run_id")
                code = status["code"]
                span.update_name(f"{method} {route}")
                span.set_attribute("http.request.method", method)
                span.set_attribute("http.route", route)
                span.set_attribute("http.response.status_code", code)
                if project:
                    span.set_attribute("arg.project", project)
                if run_id:
                    span.set_attribute("arg.run_id", run_id)
                if code >= 500:
                    span.set_status(trace.StatusCode.ERROR)
                self.t.requests.labels(method=method, route=route, status=str(code)).inc()
                self.t.latency.labels(method=method, route=route).observe(dur)
                ctx = span.get_span_context()
                extra = {"event": "request", "method": method, "route": route, "status": code, "duration_ms": round(dur * 1000, 2),
                         "project": project, "run_id": run_id, "request_id": rid,
                         "trace_id": format(ctx.trace_id, "032x") if ctx.is_valid else None}
                self.t.log.log(logging.ERROR if code >= 500 else logging.INFO, "요청 처리", extra=extra)


def tracer_provider_from_env(service_name: str = "arg-api") -> TracerProvider | None:
    """OTEL_EXPORTER_OTLP_ENDPOINT(또는 *_TRACES_ENDPOINT)가 있을 때만 OTLP/HTTP 로 내보낸다. 없으면 None(trace 꺼짐)."""
    if not (os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT") or os.environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")):
        return None
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    provider = TracerProvider(resource=Resource.create({"service.name": os.environ.get("OTEL_SERVICE_NAME", service_name),
                                                        "service.version": VERSION}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    return provider
