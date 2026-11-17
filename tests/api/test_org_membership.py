"""Org membership API, delegated administration, offboarding cascade, DB API keys, existence hiding (#288)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from arg.adapters.model_gateway import NullModelGateway
from arg.adapters.trace_store import NullTraceStore
from arg.api.app import create_app
from arg.api.auth import ChainAuthBackend, DbTokenBackend
from arg.api.settings import Settings
from arg.db.models import OrgMember, TeamMember, TeamRole
from arg.db.session import make_session_factory

from .comp_helpers import ADMIN, audits, mkorg, mkproject, mkusers, org_member, team_member, whoami
from .conftest import _auth, hdr


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("ARG_ROLE_COMPOSITION", "on")


@pytest.fixture
def world(api, engine):
    """acme(red, blue), project pa in acme/red. alice org_admin, bob team_admin(red), carol team member(red), dave org member."""
    mkusers(engine, "alice", "bob", "carol", "dave")
    mkorg(api, "acme", "red", "blue")
    mkorg(api, "globex", "green")
    mkproject(api, engine, "pa", "acme", "red")
    for sub, role in (("alice", "org_admin"), ("bob", "member"), ("carol", "member"), ("dave", "member")):
        org_member(api, "acme", sub, role)
    team_member(api, "acme", "red", "bob", "team_admin")
    team_member(api, "acme", "red", "carol", "member")
    return api


def _add(api, who, path, subject, role=None):
    body = {"subject": subject} | ({"role": role} if role else {})
    return api.post(path, json=body, headers=hdr(who))


# ----------------------------------------------------------------------------- org member API
def test_org_member_crud_idempotent_and_audited_once(api, engine):
    mkorg(api, "acme", "red")
    body = {"subject": "dave", "role": "member"}
    r1 = api.post("/v1/orgs/acme/members", json=body, headers=ADMIN)
    r2 = api.post("/v1/orgs/acme/members", json=body, headers=ADMIN)
    assert (r1.status_code, r1.json()["changed"]) == (201, True)
    assert (r2.status_code, r2.json()["changed"]) == (200, False)
    assert len(audits(engine, "org.member.add")) == 1
    assert api.post("/v1/orgs/acme/members", json={"subject": "dave", "role": "org_admin"}, headers=ADMIN).json()["changed"] is True
    assert len(audits(engine, "org.member.role")) == 1
    assert api.get("/v1/orgs/acme/members", headers=ADMIN).json() == [{"subject": "dave", "role": "org_admin"}]
    assert api.delete("/v1/orgs/acme/members/dave", headers=ADMIN).json()["changed"] is True
    assert api.delete("/v1/orgs/acme/members/dave", headers=ADMIN).json()["changed"] is False
    assert len(audits(engine, "org.member.remove")) == 1
    assert api.post("/v1/orgs/acme/members", json={"subject": "dave", "role": "owner"}, headers=ADMIN).status_code == 422
    assert api.get("/v1/orgs/nope/members", headers=ADMIN).status_code == 404


def test_repeated_team_calls_make_no_extra_audit(world, engine):
    before = len(audits(engine))
    team_member(world, "acme", "red", "carol", "member")
    org_member(world, "acme", "dave", "member")
    assert len(audits(engine)) == before


# ----------------------------------------------------------------------------- delegated administration
def test_org_admin_manages_plain_members_but_cannot_grant_org_admin(world, engine):
    h = "alice"
    assert _add(world, h, "/v1/orgs/acme/members", "dave", "org_admin").status_code == 403
    mkusers(engine, "erin")
    assert _add(world, h, "/v1/orgs/acme/members", "erin", "member").status_code == 201
    assert world.delete("/v1/orgs/acme/members/erin", headers=hdr(h)).json()["changed"] is True
    org_member(world, "acme", "erin", "org_admin")                    # platform_admin may
    assert world.delete("/v1/orgs/acme/members/erin", headers=hdr(h)).status_code == 403       # org_admin can't remove one
    assert _add(world, h, "/v1/orgs/acme/members", "erin", "member").status_code == 403       # nor demote one
    assert world.get("/v1/orgs/acme/members", headers=hdr(h)).status_code == 200
    audit_rows = audits(engine, "org.member.add")
    assert any(a.detail.get("via") == "org_admin" for a in audit_rows)


def test_org_admin_has_full_team_rights_in_own_org_including_team_admin_and_move(world, engine):
    mkusers(engine, "erin")
    assert _add(world, "alice", "/v1/orgs/acme/teams/blue/members", "dave", "team_admin").status_code == 201
    mv = {"subject": "dave", "from_team": "blue", "to_team": "red"}
    r = world.post("/v1/orgs/acme/team-moves", json=mv, headers=hdr("alice"))
    assert r.status_code == 200 and r.json()["changed"] is True
    assert {m["subject"]: m["role"] for m in world.get("/v1/orgs/acme/teams/red/members", headers=hdr("alice")).json()}["dave"] == "team_admin"
    assert any(a.detail.get("via") == "org_admin" for a in audits(engine, "team.member.move"))
    # org admin of another org gets nothing here
    assert _add(world, "alice", "/v1/orgs/globex/teams/green/members", "dave").status_code == 403


def test_team_admin_limits(world, engine):
    mkusers(engine, "erin")
    b = "bob"
    assert _add(world, b, "/v1/orgs/acme/teams/red/members", "dave", "member").status_code == 201        # own team, plain member
    assert _add(world, b, "/v1/orgs/acme/teams/red/members", "dave", "team_admin").status_code == 403    # cannot grant team_admin
    assert _add(world, b, "/v1/orgs/acme/teams/blue/members", "erin", "member").status_code == 403       # other team
    team_member(world, "acme", "red", "alice", "team_admin")
    assert world.delete("/v1/orgs/acme/teams/red/members/alice", headers=hdr(b)).status_code == 403      # another team_admin
    assert _add(world, b, "/v1/orgs/acme/teams/red/members", "alice", "member").status_code == 403       # nor demote one
    mv = {"subject": "carol", "from_team": "red", "to_team": "blue"}
    assert world.post("/v1/orgs/acme/team-moves", json=mv, headers=hdr(b)).status_code == 403            # cannot move
    assert world.delete("/v1/orgs/acme/teams/red/members/dave", headers=hdr(b)).json()["changed"] is True
    assert world.get("/v1/orgs/acme/members", headers=hdr(b)).status_code == 403                          # no org member API
    assert any(a.detail.get("via") == "team_admin" for a in audits(engine, "team.member.add"))


def test_team_admin_without_org_membership_has_no_authority(world, engine):
    with Session(engine) as s:
        s.query(OrgMember).filter(OrgMember.subject == "bob").delete()
        s.commit()
    assert _add(world, "bob", "/v1/orgs/acme/teams/red/members", "dave").status_code == 403


def test_non_user_subject_is_422_for_delegates_but_not_platform_admin(world, engine):
    assert _add(world, "alice", "/v1/orgs/acme/members", "ghost").status_code == 422
    assert _add(world, "alice", "/v1/orgs/acme/teams/red/members", "ghost").status_code == 422
    assert _add(world, "bob", "/v1/orgs/acme/teams/red/members", "ghost").status_code == 422
    assert _add(world, "admin", "/v1/orgs/acme/members", "ghost").status_code == 201
    assert _add(world, "admin", "/v1/orgs/acme/teams/red/members", "ghost").status_code == 201


def test_put_project_team_is_platform_admin_only(world):
    for who in ("alice", "bob"):
        assert world.put("/v1/projects/pa/team", json={"team": "blue"}, headers=hdr(who)).status_code == 403
    assert world.put("/v1/projects/pa/team", json={"team": "red"}, headers=ADMIN).status_code == 200


def test_org_and_team_creation_stay_platform_admin_only(world):
    assert world.post("/v1/orgs/acme/teams", json={"slug": "x", "name": "x"}, headers=hdr("alice")).status_code == 403
    assert world.post("/v1/orgs", json={"slug": "x", "name": "x"}, headers=hdr("alice")).status_code == 403


# ----------------------------------------------------------------------------- existence hiding
def test_same_403_for_existing_and_missing_org_and_team(world):
    for who in ("dave", "carol", "bob"):      # member / team member / team admin: none of them may touch the *org* API
        a = world.get("/v1/orgs/acme/members", headers=hdr(who))
        b = world.get("/v1/orgs/nope/members", headers=hdr(who))
        assert (a.status_code, a.json()) == (b.status_code, b.json()) == (403, a.json())
    for who in ("dave", "carol"):
        path = "/v1/orgs/{o}/teams/{t}/members"
        cases = [("acme", "red"), ("acme", "nope"), ("nope", "red"), ("nope", "nope")]
        outs = [(world.post(path.format(o=o, t=t), json={"subject": "dave"}, headers=hdr(who))) for o, t in cases]
        assert {(r.status_code, r.text) for r in outs} == {(403, outs[0].text)}
        outs = [world.delete(path.format(o=o, t=t) + "/dave", headers=hdr(who)) for o, t in cases]
        assert {(r.status_code, r.text) for r in outs} == {(403, outs[0].text)}
    # platform_admin sees 404 for the missing ones
    assert world.get("/v1/orgs/nope/members", headers=ADMIN).status_code == 404
    assert world.get("/v1/orgs/acme/teams/nope/members", headers=ADMIN).status_code == 404


# ----------------------------------------------------------------------------- offboarding
def test_removing_org_member_cascades_team_rows_with_one_audit_each(world, engine, on):
    team_member(world, "acme", "blue", "carol", "team_admin")
    assert whoami(world, "carol", "pa")[0] == 200
    r = world.delete("/v1/orgs/acme/members/carol", headers=ADMIN)
    assert r.json() == {"subject": "carol", "changed": True, "removed_team_memberships": 2}
    with Session(engine) as s:
        assert s.scalar(select(TeamMember.id).where(TeamMember.subject == "carol")) is None
    assert whoami(world, "carol", "pa")[0] == 403               # next request
    rows = [a for a in audits(engine, "team.member.remove") if a.target_id == "carol"]
    assert sorted(a.detail["team"] for a in rows) == ["blue", "red"]
    assert all(a.detail["reason"] == "org_member_removed" for a in rows)
    assert len([a for a in audits(engine, "org.member.remove") if a.target_id == "carol"]) == 1


def test_offboarding_leaves_other_orgs_untouched(world, engine):
    mkusers(engine, "carol")
    org_member(world, "globex", "carol")
    team_member(world, "globex", "green", "carol")
    world.delete("/v1/orgs/acme/members/carol", headers=ADMIN)
    with Session(engine) as s:
        assert s.scalar(select(OrgMember.id).where(OrgMember.subject == "carol")) is not None
        assert s.scalar(select(TeamMember.id).where(TeamMember.subject == "carol")) is not None


def test_removal_by_org_admin_cascades_too(world, engine, on):
    assert world.delete("/v1/orgs/acme/members/carol", headers=hdr("alice")).json()["removed_team_memberships"] == 1
    assert whoami(world, "carol", "pa")[0] == 403


def test_orphan_team_rows_are_cleaned_by_removal_and_grant_nothing(world, engine, on):
    mkusers(engine, "erin")
    with Session(engine) as s:       # orphan: team row without org row
        team = s.scalar(select(TeamMember.team_id).where(TeamMember.subject == "carol"))
        s.add(TeamMember(team_id=team, subject="erin", role=TeamRole.member))
        s.commit()
    assert whoami(world, "erin", "pa")[0] == 403
    r = world.delete("/v1/orgs/acme/members/erin", headers=ADMIN).json()
    assert r["changed"] is True and r["removed_team_memberships"] == 1
    assert world.delete("/v1/orgs/acme/members/erin", headers=ADMIN).json()["changed"] is False


# ----------------------------------------------------------------------------- DB API keys
@pytest.fixture
def key_client(engine, tmp_path, executor):
    sf = make_session_factory(engine)
    app = create_app(Settings(), sf, ChainAuthBackend([_auth(tmp_path), DbTokenBackend(sf)]), executor, NullModelGateway(), NullTraceStore())
    with TestClient(app) as c:
        yield c


def test_db_key_gets_explicit_member_only_and_cannot_write_org_or_team(key_client, engine, on):
    c = key_client
    mkusers(engine, "alice", "bob", "dave")
    mkorg(c, "acme", "red")
    mkproject(c, engine, "pa", "acme", "red")
    org_member(c, "acme", "alice", "org_admin")
    org_member(c, "acme", "bob")
    team_member(c, "acme", "red", "bob", "team_admin")
    assert whoami(c, "alice", "pa") == (200, "evaluator", "org:acme")
    ka = c.post("/v1/keys", json={"name": "k"}, headers=hdr("alice")).json()["token"]
    kb = c.post("/v1/keys", json={"name": "k"}, headers=hdr("bob")).json()["token"]
    for key in (ka, kb):                                               # keys do not inherit org/team roles
        assert c.get("/v1/projects/pa", headers=hdr(key)).status_code == 403
        assert c.get("/v1/projects", headers=hdr(key)).json() == []
    c.post("/v1/projects/pa/members", json={"subject": "alice", "role": "viewer"}, headers=ADMIN)
    assert whoami(c, "alice", "pa") == (200, "evaluator", "org:acme")          # session/file token: composed
    r = c.get("/v1/projects/pa", headers=hdr(ka)).json()
    assert (r["my_role"], r["role_source"]) == ("viewer", "member")            # key: explicit only
    assert [p["slug"] for p in c.get("/v1/projects", headers=hdr(ka)).json()] == ["pa"]
    # org/team admin APIs reject keys even for an org_admin / team_admin subject
    assert c.post("/v1/orgs/acme/members", json={"subject": "dave"}, headers=hdr(ka)).status_code == 403
    assert c.get("/v1/orgs/acme/members", headers=hdr(ka)).status_code == 403
    assert c.post("/v1/orgs/acme/teams/red/members", json={"subject": "dave"}, headers=hdr(kb)).status_code == 403
    assert c.delete("/v1/orgs/acme/teams/red/members/bob", headers=hdr(kb)).status_code == 403
    assert c.post("/v1/orgs/acme/team-moves", json={"subject": "bob", "from_team": "red", "to_team": "red"}, headers=hdr(ka)).status_code == 403


# ----------------------------------------------------------------------------- dormant rows (security review L1)
def test_team_rows_need_an_org_membership_first(world, engine):
    # A team row for a non-member would be dormant and silently become live when the subject later joins the org.
    mkusers(engine, "erin")
    for who in ("admin", "alice", "bob"):
        assert _add(world, who, "/v1/orgs/acme/teams/red/members", "erin", "member").status_code == 422, who
    with Session(engine) as s:
        assert s.scalar(select(TeamMember.id).where(TeamMember.subject == "erin")) is None
    org_member(world, "acme", "erin", "member")
    assert _add(world, "bob", "/v1/orgs/acme/teams/red/members", "erin", "member").status_code == 201


def test_move_does_not_carry_a_dormant_row_into_another_team(world, engine):
    from arg.db.models import Team
    mkusers(engine, "erin")
    with Session(engine) as s:                     # a stray red row for a non-member (e.g. written before this check existed)
        red = s.scalar(select(Team.id).where(Team.slug == "red"))
        s.add(TeamMember(team_id=red, subject="erin", role=TeamRole.member))
        s.commit()
    mv = {"subject": "erin", "from_team": "red", "to_team": "blue"}
    assert world.post("/v1/orgs/acme/team-moves", json=mv, headers=hdr("alice")).status_code == 422
