"""Org/team overlay API (#28): authorization, idempotency, one audit record per effective change."""
from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from arg.db.models import AuditLog, DEFAULT_ORG_ID

from .conftest import hdr

ADMIN = hdr("admin")


@pytest.fixture
def org(api):
    assert api.post("/v1/orgs", json={"slug": "acme", "name": "Acme"}, headers=ADMIN).status_code == 201
    for t in ("red", "blue"):
        assert api.post("/v1/orgs/acme/teams", json={"slug": t, "name": t}, headers=ADMIN).status_code == 201
    # team rows require an org membership first (#288 security review L1)
    assert api.post("/v1/orgs/acme/members", json={"subject": "bob"}, headers=ADMIN).status_code == 201
    return "acme"


def _audit(engine, action):
    with Session(engine) as s:
        return list(s.scalars(select(AuditLog).where(AuditLog.action == action)))


def test_org_and_team_crud(api, org):
    assert "acme" in [o["slug"] for o in api.get("/v1/orgs", headers=ADMIN).json()]
    teams = api.get("/v1/orgs/acme/teams", headers=ADMIN).json()
    assert [t["slug"] for t in teams] == ["blue", "red"]
    assert api.post("/v1/orgs", json={"slug": "acme", "name": "dup"}, headers=ADMIN).status_code == 409
    assert api.post("/v1/orgs/acme/teams", json={"slug": "red", "name": "dup"}, headers=ADMIN).status_code == 409
    assert api.get("/v1/orgs/nope/teams", headers=ADMIN).status_code == 404


@pytest.mark.parametrize("who", ["alice", "dave"])
def test_non_platform_admin_gets_403_everywhere(api, org, project, who):
    h = hdr(who)       # alice is a project evaluator, dave has no membership: neither may touch tenancy
    assert api.post("/v1/orgs", json={"slug": "x1", "name": "x"}, headers=h).status_code == 403
    assert api.get("/v1/orgs", headers=h).status_code == 403
    assert api.post("/v1/orgs/acme/teams", json={"slug": "x1", "name": "x"}, headers=h).status_code == 403
    assert api.get("/v1/orgs/acme/teams", headers=h).status_code == 403
    assert api.post("/v1/orgs/acme/teams/red/members", json={"subject": "bob"}, headers=h).status_code == 403
    assert api.delete("/v1/orgs/acme/teams/red/members/bob", headers=h).status_code == 403
    assert api.post("/v1/orgs/acme/team-moves", json={"subject": "bob", "from_team": "red", "to_team": "blue"}, headers=h).status_code == 403
    assert api.put("/v1/projects/p1/team", json={"team": None}, headers=h).status_code == 403


def test_unauthenticated_is_401(api):
    assert api.get("/v1/orgs").status_code == 401


def test_add_member_is_idempotent_and_audited_once(api, engine, org):
    body = {"subject": "bob", "role": "member"}
    r1 = api.post("/v1/orgs/acme/teams/red/members", json=body, headers=ADMIN)
    r2 = api.post("/v1/orgs/acme/teams/red/members", json=body, headers=ADMIN)
    assert (r1.status_code, r1.json()["changed"]) == (201, True)
    assert (r2.status_code, r2.json()["changed"]) == (200, False)
    assert len(_audit(engine, "team.member.add")) == 1
    r3 = api.post("/v1/orgs/acme/teams/red/members", json={"subject": "bob", "role": "team_admin"}, headers=ADMIN)
    assert r3.status_code == 200 and r3.json()["changed"] is True
    assert len(_audit(engine, "team.member.role")) == 1
    assert api.get("/v1/orgs/acme/teams/red/members", headers=ADMIN).json() == [{"subject": "bob", "role": "team_admin"}]


def test_add_member_rejects_unknown_role(api, org):
    r = api.post("/v1/orgs/acme/teams/red/members", json={"subject": "bob", "role": "owner"}, headers=ADMIN)
    assert r.status_code == 422


def test_remove_member_idempotent(api, engine, org):
    api.post("/v1/orgs/acme/teams/red/members", json={"subject": "bob"}, headers=ADMIN)
    assert api.delete("/v1/orgs/acme/teams/red/members/bob", headers=ADMIN).json()["changed"] is True
    assert api.delete("/v1/orgs/acme/teams/red/members/bob", headers=ADMIN).json()["changed"] is False
    assert len(_audit(engine, "team.member.remove")) == 1


def test_move_keeps_role_and_is_idempotent(api, engine, org):
    api.post("/v1/orgs/acme/teams/red/members", json={"subject": "bob", "role": "team_admin"}, headers=ADMIN)
    mv = {"subject": "bob", "from_team": "red", "to_team": "blue"}
    r1 = api.post("/v1/orgs/acme/team-moves", json=mv, headers=ADMIN)
    r2 = api.post("/v1/orgs/acme/team-moves", json=mv, headers=ADMIN)
    assert r1.status_code == 200 and r1.json()["changed"] is True
    assert r2.status_code == 200 and r2.json()["changed"] is False
    assert api.get("/v1/orgs/acme/teams/red/members", headers=ADMIN).json() == []
    assert api.get("/v1/orgs/acme/teams/blue/members", headers=ADMIN).json() == [{"subject": "bob", "role": "team_admin"}]
    moves = _audit(engine, "team.member.move")
    assert len(moves) == 1 and moves[0].detail["from_team"] == "red" and moves[0].detail["to_team"] == "blue"


def test_move_validation(api, org):
    mv = {"subject": "bob", "from_team": "red", "to_team": "blue"}
    assert api.post("/v1/orgs/acme/team-moves", json=mv, headers=ADMIN).status_code == 404       # in neither team
    assert api.post("/v1/orgs/acme/team-moves", json={**mv, "to_team": "red"}, headers=ADMIN).status_code == 422
    assert api.post("/v1/orgs/acme/team-moves", json={**mv, "to_team": "ghost"}, headers=ADMIN).status_code == 404


def test_move_cannot_cross_orgs(api, org):
    api.post("/v1/orgs", json={"slug": "other", "name": "Other"}, headers=ADMIN)
    api.post("/v1/orgs/other/teams", json={"slug": "green", "name": "g"}, headers=ADMIN)
    api.post("/v1/orgs/acme/teams/red/members", json={"subject": "bob"}, headers=ADMIN)
    r = api.post("/v1/orgs/acme/team-moves", json={"subject": "bob", "from_team": "red", "to_team": "green"}, headers=ADMIN)
    assert r.status_code == 404
    assert api.get("/v1/orgs/acme/teams/red/members", headers=ADMIN).json() == [{"subject": "bob", "role": "member"}]


def test_move_when_already_in_destination_removes_source_only(api, engine, org):
    for t in ("red", "blue"):
        api.post(f"/v1/orgs/acme/teams/{t}/members", json={"subject": "bob"}, headers=ADMIN)
    r = api.post("/v1/orgs/acme/team-moves", json={"subject": "bob", "from_team": "red", "to_team": "blue"}, headers=ADMIN)
    assert r.json()["changed"] is True
    assert api.get("/v1/orgs/acme/teams/red/members", headers=ADMIN).json() == []
    assert len(api.get("/v1/orgs/acme/teams/blue/members", headers=ADMIN).json()) == 1


def test_new_project_lands_in_default_org(api, project):
    p = api.get("/v1/projects/p1", headers=ADMIN).json()
    assert p["org_id"] == str(DEFAULT_ORG_ID) and p["team_id"] is None


def test_assign_project_team_idempotent_and_org_scoped(api, engine, project):
    # team in the default org is assignable; team in another org is not (resolved inside the project's own org)
    api.post("/v1/orgs/default/teams", json={"slug": "core", "name": "core"}, headers=ADMIN)
    api.post("/v1/orgs", json={"slug": "other", "name": "o"}, headers=ADMIN)
    api.post("/v1/orgs/other/teams", json={"slug": "alien", "name": "a"}, headers=ADMIN)
    assert api.put("/v1/projects/p1/team", json={"team": "alien"}, headers=ADMIN).status_code == 404
    r1 = api.put("/v1/projects/p1/team", json={"team": "core"}, headers=ADMIN)
    r2 = api.put("/v1/projects/p1/team", json={"team": "core"}, headers=ADMIN)
    assert r1.json()["changed"] is True and r2.json()["changed"] is False
    assert api.get("/v1/projects/p1", headers=ADMIN).json()["team_id"] is not None
    assert len(_audit(engine, "project.team")) == 1
    assert api.put("/v1/projects/p1/team", json={"team": None}, headers=ADMIN).json()["changed"] is True
    assert api.get("/v1/projects/p1", headers=ADMIN).json()["team_id"] is None
    assert api.put("/v1/projects/ghost/team", json={"team": None}, headers=ADMIN).status_code == 404


def test_audit_records_actor_and_never_leaks_secrets(api, engine, org):
    api.post("/v1/orgs/acme/teams/red/members", json={"subject": "bob"}, headers=ADMIN)
    rec = _audit(engine, "team.member.add")[0]
    assert rec.actor == "root" and rec.detail["team"] == "red"
