"""Team / org usage rollups across projects (#289): sums, join guards, null price, permissions, uniform 403, validation."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from arg.adapters.model_gateway import NullModelGateway
from arg.adapters.trace_store import NullTraceStore
from arg.api.app import create_app
from arg.api.auth import ChainAuthBackend, DbTokenBackend
from arg.api.settings import Settings
from arg.db.session import make_session_factory

from .comp_helpers import ADMIN, mkorg, mkproject, mkusers, org_member, place, team_member
from .conftest import _auth, hdr, load

DENIED = "이 조직·팀을 관리할 권한이 없다"


def post_run(api, slug, cost, tokens=1000, ts="2026-11-10T00:00:00Z", model="solar-mini4"):
    """Store one succeeded run with a known result summary in project `slug` (admin acts; usage only reads the summary)."""
    ds = api.post(f"/v1/projects/{slug}/datasets", json={"name": "ci", "version": "1", "digest": "34eb73a8222d0f9f", "n_cases": 24},
                  headers=ADMIN)
    ds = ds.json() if ds.status_code == 201 else api.get(f"/v1/projects/{slug}/datasets", headers=ADMIN).json()[0]
    rid = api.post(f"/v1/projects/{slug}/runs", json={"dataset_id": ds["id"], "ref": "head", "model": model, "prompt_id": "x", "repeats": 3},
                   headers=ADMIN).json()["id"]
    d = load("head.json")
    d["run"].update({"run_id": f"{slug}-{rid[:6]}", "created_at": ts, "tags": {"team": "tagteam", "agent": "triage"}})
    d["run"]["agent"]["model"] = model
    d["run"]["evaluator"].update({"judge_calls": 0, "judge_cost_usd": None, "judge_tokens": 0})
    d["summary"]["usage"].update({"n_calls": 10, "total_tokens": tokens, "total_prompt_tokens": tokens - 100,
                                  "total_completion_tokens": 100, "total_cost": cost})
    r = api.post(f"/v1/projects/{slug}/runs/{rid}/result", json={"status": "succeeded", "result": d, "artifact_uri": "file:///tmp/x.json"},
                 headers=ADMIN)
    assert r.status_code == 200, r.text


@pytest.fixture
def world(api, engine):
    """acme: red{pa,pb}, blue{pc}, no team{pd}; globex: green{pg}. pe = acme project holding a globex team row;
    ph = globex project holding acme's red team row. alice org_admin(acme), bob team_admin(red), carol team member(red),
    dave plain acme member, erin org_admin(globex), frank outsider."""
    mkusers(api_engine := engine, "alice", "bob", "carol", "dave", "erin", "frank")
    mkorg(api, "acme", "red", "blue")
    mkorg(api, "globex", "green")
    for p, org, team in (("pa", "acme", "red"), ("pb", "acme", "red"), ("pc", "acme", "blue"), ("pd", "acme", None), ("pg", "globex", "green")):
        mkproject(api, api_engine, p, org, team)
    mkproject(api, api_engine, "pe", "acme")
    place(api_engine, "pe", None, "green", team_org="globex")
    mkproject(api, api_engine, "ph", "globex")
    place(api_engine, "ph", None, "red", team_org="acme")
    for sub, role in (("alice", "org_admin"), ("bob", "member"), ("carol", "member"), ("dave", "member")):
        org_member(api, "acme", sub, role)
    org_member(api, "globex", "erin", "org_admin")
    team_member(api, "acme", "red", "bob", "team_admin")
    team_member(api, "acme", "red", "carol", "member")
    post_run(api, "pa", 0.25, 1000)
    post_run(api, "pb", 0.75, 2000)
    post_run(api, "pc", 1.0, 400)
    post_run(api, "pd", 2.0, 300)
    post_run(api, "pe", 9.0, 7)
    post_run(api, "pg", 4.0, 50)
    post_run(api, "ph", 8.0, 9)
    return api


def by(body, key):
    return {tuple(g["key"][k] for k in key): g for g in body["groups"]}


def project_usage(api, slug):
    return api.get(f"/v1/projects/{slug}/usage?group=model", headers=ADMIN).json()["groups"][0]


def test_team_usage_equals_sum_of_its_projects_and_excludes_others(world):
    r = world.get("/v1/orgs/acme/teams/red/usage", headers=ADMIN)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["org"], body["team"], body["projects"]) == ("acme", "red", ["pa", "pb"])
    rows = by(body, ("project",))
    assert set(rows) == {("pa",), ("pb",)}                       # other teams, other orgs and inconsistent rows are out
    total = world.get("/v1/orgs/acme/teams/red/usage?group=model", headers=ADMIN).json()["groups"][0]
    per = [project_usage(world, s) for s in ("pa", "pb")]
    assert total["runs"] == sum(p["runs"] for p in per) == 2
    assert total["tokens"] == sum(p["tokens"] for p in per) == 3000
    assert total["cost_usd"] == pytest.approx(sum(p["cost_usd"] for p in per)) and total["cost_status"] == "measured"


def test_inconsistent_team_org_is_excluded_both_ways(world):
    red = world.get("/v1/orgs/acme/teams/red/usage", headers=ADMIN).json()
    assert "ph" not in red["projects"]                           # project in globex, team row says acme/red
    green = world.get("/v1/orgs/globex/teams/green/usage", headers=ADMIN).json()
    assert green["projects"] == ["pg"]                           # pe (acme project pointing at green) stays out


def test_unknown_price_stays_null_or_partial_never_zero(world):
    post_run(world, "pb", None, 500)
    body = world.get("/v1/orgs/acme/teams/red/usage?group=project", headers=ADMIN).json()
    rows = by(body, ("project",))
    assert rows[("pa",)]["cost_status"] == "measured"
    assert rows[("pb",)]["cost_status"] == "partial" and rows[("pb",)]["cost_usd"] == pytest.approx(0.75)
    whole = world.get("/v1/orgs/acme/teams/red/usage?group=model", headers=ADMIN).json()["groups"][0]
    assert whole["cost_status"] == "partial" and whole["cost_unknown_runs"] == 1
    post_run(world, "pc", None, 1)
    only_unknown = world.get("/v1/orgs/acme/teams/blue/usage?group=project&since=2026-11-10", headers=ADMIN).json()
    pc = by(only_unknown, ("project",))[("pc",)]
    assert pc["cost_status"] == "partial"                        # one known run (1.0) + one unknown
    ds_only = world.get("/v1/orgs/acme/usage?group=project", headers=ADMIN).json()
    assert by(ds_only, ("project",))[("pd",)]["cost_status"] == "measured"


def test_org_usage_groups_by_project_team_and_differs_from_tag_team(world):
    body = world.get("/v1/orgs/acme/usage", headers=ADMIN).json()
    rows = by(body, ("project_team",))
    assert set(rows) == {("red",), ("blue",), ("(팀 없음)",)}    # pe holds a foreign team row -> shown as no team, not leaked
    assert rows[("red",)]["tokens"] == 3000 and rows[("blue",)]["tokens"] == 400
    assert rows[("(팀 없음)",)]["runs"] == 2 and rows[("(팀 없음)",)]["tokens"] == 307       # pd + pe
    assert sorted(body["projects"]) == ["pa", "pb", "pc", "pd", "pe"]
    tag = world.get("/v1/orgs/acme/usage?group=team", headers=ADMIN).json()                 # result tag, not projects.team_id
    assert list(by(tag, ("team",))) == [("tagteam",)]
    both = world.get("/v1/orgs/acme/usage?group=project_team,project", headers=ADMIN).json()
    assert by(both, ("project_team", "project"))[("red", "pa")]["runs"] == 1
    assert world.get("/v1/orgs/acme/usage?group=model", headers=ADMIN).json()["groups"][0]["tokens"] == 3000 + 400 + 307


def test_limit_applies_across_projects_newest_first(world):
    post_run(world, "pa", 1.0, 11)
    post_run(world, "pb", 1.0, 22)
    body = world.get("/v1/orgs/acme/teams/red/usage?group=model&limit=2", headers=ADMIN).json()
    assert body["limit"] == 2 and body["runs_considered"] == 2 and body["groups"][0]["tokens"] == 33
    assert world.get("/v1/orgs/acme/teams/red/usage?limit=0", headers=ADMIN).json()["limit"] == 1
    assert world.get("/v1/orgs/acme/teams/red/usage?limit=99999", headers=ADMIN).json()["limit"] == 1000


def test_since_until_window(world):
    post_run(world, "pa", 1.0, 5, ts="2026-12-05T00:00:00Z")
    base = "/v1/orgs/acme/teams/red/usage?group=model"
    assert world.get(base + "&since=2026-12-01", headers=ADMIN).json()["groups"][0]["tokens"] == 5
    assert world.get(base + "&until=2026-12-01", headers=ADMIN).json()["groups"][0]["tokens"] == 3000
    assert world.get(base + "&since=2999-01-01", headers=ADMIN).json()["groups"] == []
    assert world.get("/v1/orgs/acme/usage?group=model&since=2026-12-01", headers=ADMIN).json()["groups"][0]["tokens"] == 5


@pytest.mark.parametrize("path", ["/v1/orgs/acme/teams/red/usage", "/v1/orgs/acme/usage"])
def test_validation_422(world, path):
    assert world.get(path + "?group=colour", headers=ADMIN).status_code == 422
    assert world.get(path + "?since=not-a-date", headers=ADMIN).status_code == 422
    assert world.get(path + "?until=nope", headers=ADMIN).status_code == 422


def test_group_keys_are_scoped(world):
    assert world.get("/v1/orgs/acme/teams/red/usage?group=project_team", headers=ADMIN).status_code == 422   # one team: meaningless
    for k in ("project", "project_team"):                                                       # project-level usage has neither
        assert world.get(f"/v1/projects/pa/usage?group={k}", headers=ADMIN).status_code == 422


# ----------------------------------------------------------------------------- permissions
TEAM, ORG = "/v1/orgs/acme/teams/red/usage", "/v1/orgs/acme/usage"
MATRIX = [  # who, team usage, org usage
    ("admin", 200, 200), ("alice", 200, 200), ("bob", 200, 403), ("carol", 403, 403), ("dave", 403, 403),
    ("frank", 403, 403), ("erin", 403, 403),
]


@pytest.mark.parametrize("who,team_status,org_status", MATRIX)
def test_permission_matrix(world, who, team_status, org_status):
    assert world.get(TEAM, headers=hdr(who)).status_code == team_status
    assert world.get(ORG, headers=hdr(who)).status_code == org_status
    assert world.get(TEAM).status_code == 401


def test_team_admin_of_another_team_and_dormant_team_row_are_denied(world, engine):
    team_member(world, "acme", "blue", "dave", "team_admin")
    assert world.get("/v1/orgs/acme/teams/blue/usage", headers=hdr("dave")).status_code == 200
    assert world.get(TEAM, headers=hdr("dave")).status_code == 403
    from sqlalchemy import select
    from sqlalchemy.orm import Session
    from arg.db.models import OrgMember
    with Session(engine) as s:                                    # team_admin row without org membership grants nothing
        s.delete(s.scalar(select(OrgMember).where(OrgMember.subject == "bob")))
        s.commit()
    assert world.get(TEAM, headers=hdr("bob")).status_code == 403


def test_denied_responses_are_identical_for_existing_and_missing_org_or_team(world):
    seen = set()
    for path in (TEAM, ORG, "/v1/orgs/acme/teams/nope/usage", "/v1/orgs/nope/teams/red/usage", "/v1/orgs/nope/usage",
                 "/v1/orgs/globex/teams/green/usage", "/v1/orgs/globex/usage"):
        r = world.get(path, headers=hdr("frank"))
        assert r.status_code == 403, path
        seen.add(r.text)
    assert seen == {f'{{"detail":"{DENIED}"}}'}
    assert world.get("/v1/orgs/acme/teams/nope/usage", headers=hdr("alice")).status_code == 404   # org_admin may know their own org's teams
    assert world.get("/v1/orgs/acme/teams/nope/usage", headers=hdr("bob")).status_code == 403     # team_admin of another team may not
    assert world.get("/v1/orgs/nope/teams/red/usage", headers=ADMIN).status_code == 404            # platform admin sees 404
    assert world.get("/v1/orgs/acme/teams/nope/usage", headers=ADMIN).status_code == 404
    assert world.get("/v1/orgs/nope/usage", headers=ADMIN).status_code == 404


def test_db_api_key_is_rejected_even_for_org_admin(world, engine, tmp_path, executor):
    sf = make_session_factory(engine)
    app = create_app(Settings(), sf, ChainAuthBackend([_auth(tmp_path), DbTokenBackend(sf)]), executor, NullModelGateway(), NullTraceStore())
    with TestClient(app) as c:
        key = c.post("/v1/keys", json={"name": "k"}, headers=hdr("alice")).json()["token"]
        assert c.get(ORG, headers=hdr("alice")).status_code == 200
        for path in (TEAM, ORG):
            r = c.get(path, headers=hdr(key))
            assert (r.status_code, r.json()["detail"]) == (403, DENIED)
