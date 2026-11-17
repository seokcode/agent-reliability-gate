"""API 키 발급/목록/폐기 엔드포인트와 권한 가드 (#60).

파일 토큰(admin/alice)으로 키 관리 API 를 호출한다. 발급된 DB 키로의 재인증은 ChainAuthBackend 를
조립한 별도 앱에서 확인한다.
"""
from __future__ import annotations

import uuid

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


# ---- owner mapping (#290) ----------------------------------------------------------------------------------------
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from arg.db.models import ApiKey, AuditLog, DEFAULT_ORG_ID, Organization, Team, User

from .comp_helpers import ADMIN, mkorg, mkproject, mkusers


def _team_id(engine, org, team):
    with Session(engine) as s:
        return str(s.scalar(select(Team.id).join(Organization).where(Organization.slug == org, Team.slug == team)))


@pytest.fixture
def world(api, engine):
    """acme(red, blue) with project pa in acme/red (carol=project admin, alice=evaluator), project pn without a team, other org globex(green)."""
    mkorg(api, "acme", "red", "blue")
    mkorg(api, "globex", "green")
    mkusers(engine, "alice", "carol")
    mkproject(api, engine, "pa", org="acme", team="red")
    mkproject(api, engine, "pn", org="acme")
    for p in ("pa", "pn"):
        assert api.post(f"/v1/projects/{p}/members", json={"subject": "carol", "role": "admin"}, headers=ADMIN).status_code == 201
        assert api.post(f"/v1/projects/{p}/members", json={"subject": "alice", "role": "evaluator"}, headers=ADMIN).status_code == 201
    return engine


def test_default_key_is_user_owned_with_default_org(api, engine):
    mkusers(engine, "alice")
    body = api.post("/v1/keys", json={"name": "k"}, headers=hdr("alice")).json()
    with Session(engine) as s:
        uid = str(s.scalar(select(User.id).where(User.subject == "alice")))
    assert body["owner_type"] == "user" and body["owner_id"] == uid and body["org_id"] == str(DEFAULT_ORG_ID)
    assert all(k["owner_type"] == "user" for k in api.get("/v1/keys", headers=hdr("alice")).json())


def test_user_key_without_user_row_has_null_owner_id(api):
    body = api.post("/v1/keys", json={"name": "k"}, headers=hdr("dave")).json()
    assert body["owner_type"] == "user" and body["owner_id"] is None


def test_user_key_with_project_takes_project_org(api, world):
    body = api.post("/v1/keys", json={"name": "k", "project": "pa"}, headers=hdr("alice")).json()
    with Session(world) as s:
        assert body["org_id"] == str(s.scalar(select(Organization.id).where(Organization.slug == "acme")))


def test_user_key_with_foreign_user_owner_id_is_422(api, world):
    with Session(world) as s:
        carol = str(s.scalar(select(User.id).where(User.subject == "carol")))
    assert api.post("/v1/keys", json={"name": "k", "owner_id": carol}, headers=hdr("alice")).status_code == 422


def test_project_admin_creates_team_owned_key_with_one_audit_row(api, world):
    tid = _team_id(world, "acme", "red")
    r = api.post("/v1/keys", json={"name": "t", "owner_type": "team", "owner_id": tid, "project": "pa"}, headers=hdr("carol"))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["owner_type"] == "team" and body["owner_id"] == tid and body["subject"] == "carol"
    assert "token_hash" not in body
    with Session(world) as s:
        key = s.get(ApiKey, uuid.UUID(body["id"]))
        assert key.owner_type.value == "team" and str(key.owner_id) == tid
        rows = list(s.scalars(select(AuditLog).where(AuditLog.action == "apikey.create", AuditLog.target_id == body["id"])))
    assert len(rows) == 1 and rows[0].detail["owner_type"] == "team" and rows[0].detail["owner_id"] == tid


def test_platform_admin_can_create_team_owned_key(api, world):
    tid = _team_id(world, "acme", "red")
    r = api.post("/v1/keys", json={"name": "t", "owner_type": "team", "owner_id": tid, "project": "pa"}, headers=ADMIN)
    assert r.status_code == 201 and r.json()["owner_type"] == "team"


@pytest.mark.parametrize("who,status", [("alice", 403), ("dave", 403)])
def test_team_key_needs_project_admin(api, world, who, status):
    tid = _team_id(world, "acme", "red")
    r = api.post("/v1/keys", json={"name": "t", "owner_type": "team", "owner_id": tid, "project": "pa"}, headers=hdr(who))
    assert r.status_code == status


def test_team_key_other_team_other_org_no_team_and_bad_input_are_422(api, world):
    cases = {
        "other team same org": {"owner_id": _team_id(world, "acme", "blue"), "project": "pa"},
        "team of another org": {"owner_id": _team_id(world, "globex", "green"), "project": "pa"},
        "project without team": {"owner_id": _team_id(world, "acme", "red"), "project": "pn"},
        "unknown team": {"owner_id": str(uuid.uuid4()), "project": "pa"},
        "not a uuid": {"owner_id": "nope", "project": "pa"},
        "missing project": {"owner_id": _team_id(world, "acme", "red")},
        "missing owner_id": {"project": "pa"},
    }
    for label, extra in cases.items():
        r = api.post("/v1/keys", json={"name": "t", "owner_type": "team", **extra}, headers=hdr("carol"))
        assert r.status_code == 422, (label, r.status_code, r.text)
    with Session(world) as s:
        assert s.scalar(select(ApiKey.id).where(ApiKey.owner_type == "team")) is None     # nothing was written


def test_unknown_project_is_indistinguishable_for_non_admin(api, world):
    tid = _team_id(world, "acme", "red")
    r = api.post("/v1/keys", json={"name": "t", "owner_type": "team", "owner_id": tid, "project": "nope"}, headers=hdr("carol"))
    assert r.status_code == 403
    r2 = api.post("/v1/keys", json={"name": "k", "project": "nope"}, headers=hdr("alice"))
    assert r2.status_code == 422


def test_invalid_owner_type_is_422(api):
    assert api.post("/v1/keys", json={"name": "k", "owner_type": "org"}, headers=hdr("alice")).status_code == 422
