"""ARG API 앱 팩토리. 실행: `uvicorn arg.api.app:app` (설정은 환경변수: ARG_DATABASE_URL, ARG_API_TOKENS_FILE, ...).

브라우저는 이 API 만 호출한다. LiteLLM·Langfuse·DB 주소와 키는 서버 쪽에서만 읽고 응답에 싣지 않는다."""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from .. import notify
from ..adapters import model_gateway as mg
from ..adapters import trace_store as ts
from ..db import session as dbs
from ..executor import Executor, NoopExecutor
from .auth import AuthBackend, ChainAuthBackend, DbTokenBackend, TokenFileBackend
from .auth_routes import router as auth_router
from .ratelimit import LoginRateLimiter
from .routes import router
from .settings import Settings
from .org_members import router as org_members_router
from .tenancy import router as tenancy_router
from .usage_rollup import router as usage_rollup_router
from .telemetry import Telemetry, TelemetryMiddleware, setup_logging, tracer_provider_from_env


def _executor(name: str) -> Executor:
    if name in ("", "noop"):
        return NoopExecutor()
    from .. import executors     # P4: local / k8s 실행기
    return executors.build(name)


def create_app(settings: Settings | None = None, session_factory: sessionmaker[Session] | None = None, auth: AuthBackend | None = None,
               executor: Executor | None = None, model_gateway=None, trace_store=None, telemetry: Telemetry | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    app = FastAPI(title="ARG API", version="0.1.0", docs_url="/docs", openapi_url="/openapi.json")
    app.state.settings = settings
    app.state.session_factory = session_factory or dbs.make_session_factory(dbs.make_engine())
    # 인증: 파일 토큰(기존 흐름)을 먼저 보고, 없으면 DB 발급 키(#60, CI/머신 인증)를 본다. 둘 다 AuthBackend 인터페이스.
    app.state.auth = auth or ChainAuthBackend([
        TokenFileBackend(settings.tokens_file, settings.dev_token, settings.allow_dev_token),
        DbTokenBackend(app.state.session_factory),
    ])
    app.state.executor = executor or _executor(settings.executor)
    app.state.model_gateway = model_gateway if model_gateway is not None else mg.HttpModelGateway()
    app.state.trace_store = trace_store if trace_store is not None else ts.from_env()
    # Notification outbox sender (#323). Off by default so tests drive delivery themselves; from_env turns it on.
    app.state.notify_net = {}      # tests swap resolver/opener here
    app.state.notifier = notify.Worker(app.state.session_factory)
    if settings.notify_worker:
        app.state.notifier.start()
    # 로그인 brute-force 보호(#126): in-process 슬라이딩 윈도우. 단일 노드 전제, 외부 의존 없음.
    app.state.login_limiter = LoginRateLimiter(settings.login_max_failures, settings.login_window_seconds)
    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins), allow_methods=["GET", "POST", "PATCH", "DELETE"],
                           allow_headers=["Authorization", "Content-Type"], allow_credentials=False)
    setup_logging()
    app.state.telemetry = telemetry or Telemetry(tracer_provider=tracer_provider_from_env())
    app.add_middleware(TelemetryMiddleware, telemetry=app.state.telemetry)     # 마지막에 추가 = 가장 바깥(CORS 거절 응답도 센다)
    app.include_router(router)
    app.include_router(auth_router)
    app.include_router(tenancy_router)
    app.include_router(usage_rollup_router)
    app.include_router(org_members_router)
    from .github_routes import router as github_router
    app.include_router(github_router)
    from .llm_routes import router as llm_router
    app.include_router(llm_router)
    from .notification_routes import router as notification_router
    app.include_router(notification_router)

    @app.get("/metrics", tags=["meta"], include_in_schema=False)
    def metrics(request: Request):
        t = request.app.state.telemetry
        if not t.authorized(request.headers.get("authorization", "")):
            return JSONResponse({"detail": "인증이 필요하다"}, status_code=401)
        body, ctype = t.exposition()
        return Response(body, media_type=ctype)

    @app.get("/healthz", tags=["meta"])
    def healthz():
        from ..adapter import schema_digest
        return {"status": "ok", "result_schema": schema_digest()}

    @app.get("/readyz", tags=["meta"])
    def readyz():
        try:
            with app.state.session_factory() as db:
                db.execute(text("select 1"))
            db_ok = True
        except Exception:
            db_ok = False
        body = {"database": db_ok,
                "model_gateway": {"configured": app.state.model_gateway.configured, "healthy": app.state.model_gateway.healthy()},
                "trace_store": {"configured": app.state.trace_store.configured}}
        return JSONResponse(body, status_code=200 if db_ok else 503)   # 선택 upstream 이 꺼져 있어도 준비 상태는 DB 로만 판단한다

    return app


def __getattr__(name):     # `uvicorn arg.api.app:app` 에서 import 시점 부작용(DB 연결 등)을 피하려고 지연 생성
    if name == "app":
        global app
        app = create_app()
        return app
    raise AttributeError(name)
