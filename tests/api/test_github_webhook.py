"""POST /github/webhook: 서명 검증, 중복 방지(DB), 처리 위임. 실제 GitHub·모델 호출 없음."""
import json

import pytest
from sqlalchemy import select

from arg.db.models import GithubDelivery, GithubFailure
from arg.github_app import webhook
from arg.github_app.client import GitHubClient
from arg.github_app.handler import AppSettings, Handler
from arg.github_app.store import SqlStore

SECRET = "route-secret"


class FakeHttp:
    def __init__(self):
        self.calls = []

    def __call__(self, method, url, headers, data):
        self.calls.append((method, url))
        if "/runs/" in url and "/jobs" in url:
            return 200, {}, json.dumps({"jobs": [{"id": 77, "name": "build", "conclusion": "failure"}]}).encode()
        if url.endswith("/jobs/77/logs"):
            return 200, {}, b"Run build\nerror TS2307: Cannot find module 'x'\n##[error]Process completed with exit code 2.\n"
        if "/comments" in url and method == "GET":
            return 200, {}, b"[]"
        if "/comments" in url and method == "POST":
            return 201, {}, b'{"id": 9001}'
        return 404, {}, b"{}"


@pytest.fixture
def wired(api, monkeypatch):
    monkeypatch.setenv("ARG_GITHUB_WEBHOOK_SECRET", SECRET)
    fake = FakeHttp()
    tokens = type("T", (), {"token": staticmethod(lambda i: "inst")})()
    llm = lambda model, prompt: "compile_error\nerror TS2307: Cannot find module 'x'"
    api.app.state.github_handler_factory = lambda db: Handler(
        SqlStore(db), tokens, GitHubClient(fake), llm,
        AppSettings(model="main", cross_model=None), preflight_fn=lambda roles: {"ok": True, "warnings": []})
    return api, fake


def post(api, payload, event="workflow_run", delivery="dl-1", secret=SECRET):
    body = json.dumps(payload).encode()
    h = {"X-Hub-Signature-256": webhook.sign(secret, body), "X-GitHub-Delivery": delivery, "X-GitHub-Event": event, "Content-Type": "application/json"}
    return api.post("/github/webhook", content=body, headers=h)


PAYLOAD = {"action": "completed", "repository": {"full_name": "o/r", "owner": {"login": "o"}}, "installation": {"id": 3},
           "workflow_run": {"id": 44000000001, "conclusion": "failure", "head_sha": "s", "pull_requests": [{"number": 4}],
                            "head_repository": {"full_name": "o/r"}}}


def test_bad_signature_is_rejected_and_nothing_is_stored(wired):
    api, fake = wired
    assert post(api, PAYLOAD, secret="wrong").status_code == 401
    assert fake.calls == []
    with api.app.state.session_factory() as db:
        assert db.scalars(select(GithubDelivery)).all() == []


def test_missing_secret_config_is_503(api, monkeypatch):
    monkeypatch.delenv("ARG_GITHUB_WEBHOOK_SECRET", raising=False)
    assert post(api, PAYLOAD).status_code == 503


def test_valid_delivery_is_processed_stored_and_duplicate_is_ignored(wired):
    api, fake = wired
    r = post(api, PAYLOAD)
    assert r.status_code == 200 and r.json()["outcome"] == "classified" and r.json()["comment_id"] == 9001
    with api.app.state.session_factory() as db:
        f = db.scalars(select(GithubFailure)).one()
        assert f.run_id == 44000000001 and f.job_id == 77 and f.label == "compile_error" and f.comment_id == 9001    # 21억을 넘는 id
        assert [d.delivery_id for d in db.scalars(select(GithubDelivery))] == ["dl-1"]
    n = len(fake.calls)
    again = post(api, PAYLOAD)
    assert again.json() == {"outcome": "duplicate"} and len(fake.calls) == n
    assert post(api, {"zen": "ok"}, event="ping", delivery="dl-2").json() == {"outcome": "pong"}


def test_handler_error_is_not_recorded_so_github_can_redeliver(wired):
    api, fake = wired
    api.app.state.github_handler_factory = lambda db: (_ for _ in ()).throw(RuntimeError("down"))
    with pytest.raises(RuntimeError):
        post(api, PAYLOAD)
    with api.app.state.session_factory() as db:
        assert db.scalars(select(GithubDelivery)).all() == []
