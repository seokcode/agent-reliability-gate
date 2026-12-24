import hashlib
import json
import pathlib

import fastapi.dependencies.models
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from arg.adapters.model_gateway import NullModelGateway
from arg.adapters.trace_store import NullTraceStore
from arg.api.app import create_app
from arg.api.auth import TokenFileBackend
from arg.api.settings import Settings
from arg.db.models import Base
from arg.db.session import make_session_factory

ROOT = pathlib.Path(__file__).resolve().parents[2]
FX = ROOT / "tests" / "fixtures"
TOKENS = {"admin": ("root", True), "alice": ("alice", False), "bob": ("bob", False), "carol": ("carol", False), "dave": ("dave", False), "erin": ("erin", False), "frank": ("frank", False)}


def h(t):
    return hashlib.sha256(t.encode()).hexdigest()


class FakeExecutor:
    name = "local"

    def __init__(self):
        self.submitted, self.cancelled, self.fail, self.state = [], [], False, "running"

    def submit(self, req):
        if self.fail:
            raise RuntimeError("실행기가 죽었다")
        self.submitted.append(req)
        return f"job-{req.run_id[:8]}"

    def cancel(self, job):
        self.cancelled.append(job)
        return True

    def status(self, job):
        return self.state


def _auth(tmp_path):
    f = tmp_path / "tokens.json"
    f.write_text(json.dumps({h(t): {"subject": s, "platform_admin": pa} for t, (s, pa) in TOKENS.items()}), encoding="utf-8")
    return TokenFileBackend(str(f))


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.requires_postgres)])
def engine(request, tmp_path, monkeypatch):
    if request.param == "sqlite":
        eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(eng)
        yield eng
        eng.dispose()
        return
    url = request.getfixturevalue("pg_url")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
    monkeypatch.setenv("ARG_DATABASE_URL", url)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    command.upgrade(cfg, "head")        # 운영과 같은 경로(마이그레이션)로 스키마를 만든다
    yield eng
    eng.dispose()


@pytest.fixture(autouse=True)
def _release_app():
    """FastAPI 는 호출 가능 객체의 분류 결과를 모듈 전역 lru_cache 에 담아, 시험마다 만든 앱을 통째로 붙잡는다.
    시험 전체에서 수백 MB 가 쌓여 CI 러너가 노드 메모리를 다 쓴다(#501). 운영은 앱이 하나라 해당 없다."""
    yield
    for f in vars(fastapi.dependencies.models).values():
        if hasattr(f, "cache_clear"):
            f.cache_clear()


@pytest.fixture
def executor():
    return FakeExecutor()


@pytest.fixture
def api(engine, tmp_path, executor):
    app = create_app(Settings(), make_session_factory(engine), _auth(tmp_path), executor, NullModelGateway(), NullTraceStore())
    with TestClient(app) as c:
        yield c


def hdr(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def project(api):
    """프로젝트 p1 + 멤버(alice=evaluator, bob=viewer, carol=approver). dave 는 멤버가 아니다."""
    r = api.post("/v1/projects", json={"slug": "p1", "name": "프로젝트 1"}, headers=hdr("admin"))
    assert r.status_code == 201, r.text
    for sub, role in (("alice", "evaluator"), ("bob", "viewer"), ("carol", "approver")):
        assert api.post("/v1/projects/p1/members", json={"subject": sub, "role": role}, headers=hdr("admin")).status_code == 201
    return "p1"


def load(name):
    return json.loads((FX / name).read_text(encoding="utf-8"))
