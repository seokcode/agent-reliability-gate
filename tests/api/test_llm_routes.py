"""/v1/llm: 플랫폼 관리자만, 키가 응답·감사 기록·로그에 남지 않음, SSRF 거부, 교차 판정 용도가 실행 시작에 적용됨. 모델·제공사 호출 없음(가짜 resolver·opener)."""
import json

import pytest
from sqlalchemy import select

from arg import secretbox
from arg.api import routes as api_routes
from arg.db.models import AuditLog, LlmProvider
from tests.api.conftest import hdr

PUBLIC = "93.184.216.34"
SECRET = "sk-very-secret-key-0001"


def _resolver(host, port, type=None):
    return [(2, 1, 6, "", (PUBLIC, port))]


def _opener(models):
    def op(scheme, ip, port, host, method, target, headers, body, timeout):
        return 200, {}, json.dumps({"data": [{"id": m} for m in models]}).encode()
    return op


@pytest.fixture
def llm(api, monkeypatch):
    monkeypatch.setenv("ARG_SECRET_KEYS", secretbox.generate_key())
    state = {"models": ["gpt-6-luna", "gpt-6-mini"]}
    api.app.state.llm_net = {"resolver": _resolver, "opener": lambda *a: _opener(state["models"])(*a)}
    api.state = state
    return api


def post_provider(c, **kw):
    body = {"name": "openai-main", "kind": "openai", "api_key": SECRET, **kw}
    return c.post("/v1/llm/providers", json=body, headers=hdr("admin"))


def test_only_platform_admin_can_use_it(llm):
    for method, path in (("get", "/v1/llm/providers"), ("get", "/v1/llm/kinds"), ("get", "/v1/llm/models"), ("get", "/v1/llm/roles")):
        assert getattr(llm, method)(path, headers=hdr("alice")).status_code == 403, path
    assert llm.post("/v1/llm/providers", json={"name": "x", "kind": "openai", "api_key": "k"}, headers=hdr("alice")).status_code == 403
    assert llm.get("/v1/llm/providers").status_code == 401
    kinds = llm.get("/v1/llm/kinds", headers=hdr("admin")).json()
    assert {k["kind"] for k in kinds} == {"openai", "upstage", "anthropic", "openai_compatible"}


def test_key_never_appears_in_responses_audit_or_database_plaintext(llm):
    r = post_provider(llm)
    assert r.status_code == 201
    body = r.json()
    assert body["key_set"] is True and SECRET not in r.text and "ciphertext" not in r.text
    pid = body["id"]
    assert SECRET not in llm.get("/v1/llm/providers", headers=hdr("admin")).text
    t = llm.post(f"/v1/llm/providers/{pid}/test", headers=hdr("admin"))
    assert t.status_code == 200 and t.json()["ok"] and t.json()["models"] == ["gpt-6-luna", "gpt-6-mini"] and SECRET not in t.text
    u = llm.patch(f"/v1/llm/providers/{pid}", json={"api_key": "sk-rotated-key-0002", "enabled": True}, headers=hdr("admin"))
    assert u.status_code == 200 and u.json()["changed"] == ["api_key"] and "sk-rotated" not in u.text
    with llm.app.state.session_factory() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action.like("llm.%")).order_by(AuditLog.created_at)).all()
        assert [a.action for a in rows] == ["llm.provider.create", "llm.provider.test", "llm.provider.update"]
        dump = json.dumps([a.detail for a in rows], ensure_ascii=False)
        assert SECRET not in dump and "sk-rotated" not in dump and "ciphertext" not in dump and rows[0].actor == "root"
        p = db.scalar(select(LlmProvider))
        assert SECRET not in p.secret_ciphertext and "sk-rotated" not in p.secret_ciphertext


def test_unsafe_base_urls_and_missing_master_key_are_rejected(llm, monkeypatch):
    r = llm.post("/v1/llm/providers", json={"name": "meta", "kind": "openai_compatible", "api_key": "k", "base_url": "https://169.254.169.254/v1"},
                 headers=hdr("admin"))
    assert r.status_code == 422 and "base URL" in r.json()["detail"]
    r = llm.post("/v1/llm/providers", json={"name": "plain", "kind": "openai_compatible", "api_key": "k", "base_url": "http://example.com/v1"},
                 headers=hdr("admin"))
    assert r.status_code == 422 and "https" in r.json()["detail"]
    r = post_provider(llm, kind="nope")
    assert r.status_code == 422
    monkeypatch.delenv("ARG_SECRET_KEYS")
    r = post_provider(llm, name="nokey")
    assert r.status_code == 422 and "ARG_SECRET_KEYS" in r.json()["detail"]
    with llm.app.state.session_factory() as db:
        assert db.scalars(select(LlmProvider)).all() == []
        assert db.scalars(select(AuditLog).where(AuditLog.action.like("llm.%"))).all() == []              # 실패한 시도는 기록하지 않는다


def test_private_gateway_needs_an_explicit_operator_allowance(llm, monkeypatch):
    body = {"name": "gw", "kind": "openai_compatible", "api_key": "k", "base_url": "http://gw.internal:4000"}
    assert llm.post("/v1/llm/providers", json=body, headers=hdr("admin")).status_code == 422
    llm.app.state.llm_net["resolver"] = lambda host, port, type=None: [(2, 1, 6, "", ("10.9.9.9", port))]
    monkeypatch.setenv("ARG_LLM_ALLOW_PRIVATE_HOSTS", "gw.internal")
    assert llm.post("/v1/llm/providers", json=body, headers=hdr("admin")).status_code == 201


def test_roles_models_and_delete_flow_is_audited(llm):
    pid = post_provider(llm).json()["id"]
    assert llm.get("/v1/llm/models", headers=hdr("admin")).json() == []                                   # 연결 테스트 전에는 모델 목록이 없다
    llm.post(f"/v1/llm/providers/{pid}/test", headers=hdr("admin"))
    models = llm.get("/v1/llm/models", headers=hdr("admin")).json()
    assert [m["model_id"] for m in models] == ["gpt-6-luna", "gpt-6-mini"] and models[0]["provider"] == "openai-main"
    assert llm.put("/v1/llm/roles/cross_judge", json={"model_id": "no-such-model"}, headers=hdr("admin")).status_code == 422
    ok = llm.put("/v1/llm/roles/cross_judge", json={"model_id": "gpt-6-luna"}, headers=hdr("admin"))
    assert ok.status_code == 200 and ok.json()["provider"] == "openai-main"
    assert llm.get("/v1/llm/roles", headers=hdr("admin")).json()["cross_judge"]["model_id"] == "gpt-6-luna"
    d = llm.delete(f"/v1/llm/providers/{pid}", headers=hdr("admin"))
    assert d.status_code == 200 and d.json()["cleared_roles"] == ["cross_judge"]
    assert llm.get("/v1/llm/roles", headers=hdr("admin")).json()["cross_judge"] is None
    assert llm.delete("/v1/llm/roles/bogus", headers=hdr("admin")).status_code == 404
    assert llm.delete(f"/v1/llm/providers/{pid}", headers=hdr("admin")).status_code == 404
    with llm.app.state.session_factory() as db:
        acts = [a.action for a in db.scalars(select(AuditLog).where(AuditLog.action.like("llm.%")).order_by(AuditLog.created_at))]
        assert acts == ["llm.provider.create", "llm.provider.test", "llm.role.set", "llm.provider.delete"]


def test_cross_judge_role_is_what_the_next_run_uses_and_falls_back_when_unset(llm, monkeypatch):
    monkeypatch.setenv("ARG_EVAL_CROSS_JUDGE", "solar-mini4")
    with llm.app.state.session_factory() as db:
        assert api_routes._cluster_cross_judge(db) == "solar-mini4"                                      # 지정 없음 -> Helm 값
        assert api_routes._cluster_cross_judge() == "solar-mini4"
    pid = post_provider(llm).json()["id"]
    llm.post(f"/v1/llm/providers/{pid}/test", headers=hdr("admin"))
    llm.put("/v1/llm/roles/cross_judge", json={"model_id": "gpt-6-luna"}, headers=hdr("admin"))
    with llm.app.state.session_factory() as db:
        assert api_routes._cluster_cross_judge(db) == "gpt-6-luna" and api_routes._llm_role_set(db) is True      # 재배포 없이 다음 실행부터
        assert api_routes._cluster_cross_judge() == "solar-mini4"                                         # DB 를 안 주는 호출(예전 방식)은 그대로
    llm.patch(f"/v1/llm/providers/{pid}", json={"enabled": False}, headers=hdr("admin"))
    with llm.app.state.session_factory() as db:
        assert api_routes._cluster_cross_judge(db) == "solar-mini4" and api_routes._llm_role_set(db) is False   # 제공사를 끄면 되돌아간다


def test_executor_prefers_the_request_cross_judge_over_the_helm_value(monkeypatch):
    from arg import executors
    from arg.executor import RunRequest
    seen = {}
    monkeypatch.setenv("ARG_EVAL_CROSS_JUDGE", "solar-mini4")

    def fake_build(req, **kw):
        seen["cross"] = kw["cross_judge"]
        return {"metadata": {"name": "job-x"}}
    monkeypatch.setattr(executors, "build_job_manifest", fake_build)
    ex = executors.KubernetesExecutor.__new__(executors.KubernetesExecutor)
    ex.image, ex.namespace, ex.api_url, ex.service_account, ex.timeout_seconds = "img", "ns", "http://api", "sa", 60
    ex.model_secret, ex._http, ex._base, ex._problems = None, (lambda m, u, b: (201, {})), "https://k", {}
    base = dict(run_id="r", project_slug="p", ref="head", model="m", prompt_id="x", repeats=1, judge=None, dataset_name="d",
                dataset_version="1", dataset_digest="dg", dataset_source_uri=None)
    ex.submit(RunRequest(**base, cross_judge="gpt-6-luna"))
    assert seen["cross"] == "gpt-6-luna"
    ex.submit(RunRequest(**base))
    assert seen["cross"] == "solar-mini4"
