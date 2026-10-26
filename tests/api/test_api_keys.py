"""API 키 발급/목록/폐기 엔드포인트와 권한 가드 (#60).

파일 토큰(admin/alice)으로 키 관리 API 를 호출한다. 발급된 DB 키로의 재인증은 ChainAuthBackend 를
조립한 별도 앱에서 확인한다.
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from arg.adapters.model_gateway import NullModelGateway
from arg.adapters.trace_store import NullTraceStore
from arg.api.app import create_app
from arg.api.auth import ChainAuthBackend, DbTokenBackend
from arg.api.settings import Settings
from arg.db.session import make_session_factory

from .conftest import FakeExecutor, _auth, hdr


def test_create_returns_full_token_once_and_masks_hash(api):
    r = api.post("/v1/keys", json={"name": "ci"}, headers=hdr("alice"))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["token"].startswith("arg_")          # 전체 토큰 1회 노출
    assert "token_hash" not in body                  # 해시는 절대 노출 안 함
    assert body["masked"].startswith("arg_…")
    assert body["subject"] == "alice" and body["active"] is True
    assert r.headers.get("cache-control") == "no-store"


def test_list_shows_only_own_keys_for_non_admin(api):
    api.post("/v1/keys", json={"name": "alice-key"}, headers=hdr("alice"))
    api.post("/v1/keys", json={"name": "carol-key"}, headers=hdr("carol"))
    alice = api.get("/v1/keys", headers=hdr("alice")).json()
    assert [k["subject"] for k in alice] == ["alice"]
    # 관리자는 전체
    allk = api.get("/v1/keys", headers=hdr("admin")).json()
    assert {k["subject"] for k in allk} >= {"alice", "carol"}
    assert all("token" not in k and "token_hash" not in k for k in allk)


def test_non_admin_cannot_create_key_for_other_subject(api):
    r = api.post("/v1/keys", json={"name": "x", "subject": "carol"}, headers=hdr("alice"))
    assert r.status_code == 403


def test_admin_can_create_key_for_other_subject(api):
    r = api.post("/v1/keys", json={"name": "x", "subject": "carol"}, headers=hdr("admin"))
    assert r.status_code == 201 and r.json()["subject"] == "carol"


def test_revoke_own_key_is_idempotent(api):
    kid = api.post("/v1/keys", json={"name": "k"}, headers=hdr("alice")).json()["id"]
    r1 = api.post(f"/v1/keys/{kid}/revoke", headers=hdr("alice"))
    assert r1.status_code == 200 and r1.json()["active"] is False
    r2 = api.post(f"/v1/keys/{kid}/revoke", headers=hdr("alice"))      # 멱등
    assert r2.status_code == 200 and r2.json()["active"] is False


def test_cannot_revoke_someone_elses_key_404(api):
    kid = api.post("/v1/keys", json={"name": "k"}, headers=hdr("carol")).json()["id"]
    r = api.post(f"/v1/keys/{kid}/revoke", headers=hdr("alice"))        # 타인 키 → 존재 은폐 404
    assert r.status_code == 404


def test_list_keys_with_expiry_does_not_crash(api):
    """만료일 있는 키를 나열해도 naive/aware datetime 비교로 500 이 나지 않는다(opus 결함1 회귀)."""
    r = api.post("/v1/keys", json={"name": "ci", "expires_in_days": 1}, headers=hdr("alice"))
    assert r.status_code == 201 and r.json()["active"] is True
    lst = api.get("/v1/keys", headers=hdr("alice"))
    assert lst.status_code == 200
    assert lst.json()[0]["active"] is True and lst.json()[0]["expires_at"] is not None


def test_issued_db_key_authenticates_via_chain(engine, tmp_path, executor):
    """발급한 DB 키로 실제 보호 엔드포인트에 접근된다(ChainAuthBackend: 파일 → DB)."""
    sf = make_session_factory(engine)
    auth = ChainAuthBackend([_auth(tmp_path), DbTokenBackend(sf)])
    app = create_app(Settings(), sf, auth, executor, NullModelGateway(), NullTraceStore())
    with TestClient(app) as c:
        token = c.post("/v1/keys", json={"name": "ci"}, headers=hdr("alice")).json()["token"]
        # 발급된 DB 키로 /v1/keys 조회 → alice 로 인증되어야 함
        r = c.get("/v1/keys", headers=hdr(token))
        assert r.status_code == 200
        assert all(k["subject"] == "alice" for k in r.json())


def test_revoked_db_key_rejected_via_chain(engine, tmp_path, executor):
    sf = make_session_factory(engine)
    auth = ChainAuthBackend([_auth(tmp_path), DbTokenBackend(sf)])
    app = create_app(Settings(), sf, auth, executor, NullModelGateway(), NullTraceStore())
    with TestClient(app) as c:
        created = c.post("/v1/keys", json={"name": "ci"}, headers=hdr("alice")).json()
        token, kid = created["token"], created["id"]
        assert c.get("/v1/keys", headers=hdr(token)).status_code == 200
        c.post(f"/v1/keys/{kid}/revoke", headers=hdr("alice"))
        assert c.get("/v1/keys", headers=hdr(token)).status_code == 401   # 폐기 후 거부


def test_db_key_cannot_mint_another_key(engine, tmp_path, executor):
    """DB 키로 인증한 요청은 새 키를 발급할 수 없다(폐기 우회 방지, opus 결함2 회귀)."""
    sf = make_session_factory(engine)
    auth = ChainAuthBackend([_auth(tmp_path), DbTokenBackend(sf)])
    app = create_app(Settings(), sf, auth, executor, NullModelGateway(), NullTraceStore())
    with TestClient(app) as c:
        token = c.post("/v1/keys", json={"name": "ci"}, headers=hdr("alice")).json()["token"]
        # 발급된 DB 키로 또 키를 만들려 하면 403
        r = c.post("/v1/keys", json={"name": "child"}, headers=hdr(token))
        assert r.status_code == 403
        # 파일 토큰(alice)으로는 여전히 발급 가능
        assert c.post("/v1/keys", json={"name": "ok"}, headers=hdr("alice")).status_code == 201
