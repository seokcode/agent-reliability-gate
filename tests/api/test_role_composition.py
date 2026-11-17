"""Role composition (#288, ADR-0002 amendment): mapping, cap, tenant boundary, listing == access, audit `via`."""
from __future__ import annotations

import itertools

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from arg.api import rolecomp
from arg.api.auth import ROLE_ORDER, Principal
from arg.db.models import Member, OrgMember, OrgRole, Organization, Project, Role, Team, TeamMember, TeamRole

from .comp_helpers import ADMIN, NOT_FOUND_OR_DENIED, audits, mkorg, mkproject, mkusers, org_member, place, team_member, whoami
from .conftest import hdr


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("ARG_ROLE_COMPOSITION", "on")


@pytest.fixture
def world(api, engine):
    """acme(red, blue) + globex(green); project pa in acme/red. alice org_admin, bob team_admin(red), carol team member(red),
    dave org member only; every one of them is also a User row."""
    mkusers(engine, "alice", "bob", "carol", "dave")
    mkorg(api, "acme", "red", "blue")
    mkorg(api, "globex", "green")
    mkproject(api, engine, "pa", "acme", "red")
    for sub, role in (("alice", "org_admin"), ("bob", "member"), ("carol", "member"), ("dave", "member")):
        org_member(api, "acme", sub, role)
    team_member(api, "acme", "red", "bob", "team_admin")
    team_member(api, "acme", "red", "carol", "member")
    return api


def test_cap_is_evaluator():
    assert rolecomp.DERIVED_ROLE_CAP == Role.evaluator


@pytest.mark.parametrize("flag, expect", [
    ("on", {"alice": (200, "evaluator", "org:acme"), "bob": (200, "evaluator", "team:red"),
            "carol": (200, "viewer", "team:red"), "dave": (403, None, None)}),
    ("off", {"alice": (403, None, None), "bob": (403, None, None), "carol": (403, None, None), "dave": (403, None, None)}),
])
def test_mapping_on_and_off(world, monkeypatch, flag, expect):
    monkeypatch.setenv("ARG_ROLE_COMPOSITION", flag)
    for who, want in expect.items():
        assert whoami(world, who, "pa") == want, who


def test_flag_unset_or_garbage_means_off(world, monkeypatch):
    monkeypatch.delenv("ARG_ROLE_COMPOSITION", raising=False)
    assert whoami(world, "alice", "pa")[0] == 403
    monkeypatch.setenv("ARG_ROLE_COMPOSITION", "yes please")
    assert whoami(world, "alice", "pa")[0] == 403


def test_toggle_takes_effect_on_next_request(world, monkeypatch):
    monkeypatch.setenv("ARG_ROLE_COMPOSITION", "on")
    assert whoami(world, "bob", "pa")[0] == 200
    monkeypatch.setenv("ARG_ROLE_COMPOSITION", "off")
    assert whoami(world, "bob", "pa")[0] == 403


def test_derived_role_never_exceeds_cap_for_any_combination(engine, on):
    """Exhaustive over explicit role x org role x team role (includes org_admin + team_admin at once)."""
    explicit = [None, *Role]
    org_roles = [None, *OrgRole]
    team_roles = [None, *TeamRole]
    combos = list(itertools.product(explicit, org_roles, team_roles))
    with Session(engine) as s:
        org = Organization(slug="o", name="o")
        s.add(org)
        s.flush()
        team = Team(org_id=org.id, slug="t", name="t")
        s.add(team)
        s.flush()
        proj = Project(slug="px", name="px", org_id=org.id, team_id=team.id)
        s.add(proj)
        s.flush()
        for i, (e, o, t) in enumerate(combos):
            sub = f"u{i}"
            if e:
                s.add(Member(project_id=proj.id, subject=sub, role=e))
            if o:
                s.add(OrgMember(org_id=org.id, subject=sub, role=o))
            if t and o:      # team rows are inert without an org row; also test that below
                s.add(TeamMember(team_id=team.id, subject=sub, role=t))
        s.commit()
        for i, (e, o, t) in enumerate(combos):
            role, source = rolecomp.effective_role(s, Principal(f"u{i}"), proj)
            derived = []
            if o == OrgRole.org_admin:
                derived.append(Role.evaluator)
            if t and o:
                derived.append(Role.evaluator if t == TeamRole.team_admin else Role.viewer)
            want = max([x for x in [e, *derived] if x], key=lambda r: ROLE_ORDER[r], default=None)
            assert role == want, (e, o, t, role, want)
            if e is None and role is not None:       # purely derived => never above the cap, source is not "member"
                assert ROLE_ORDER[role] <= ROLE_ORDER[rolecomp.DERIVED_ROLE_CAP]
                assert source != "member"


def test_composition_only_raises(world, engine, on):
    world.post("/v1/projects/pa/members", json={"subject": "carol", "role": "admin"}, headers=ADMIN)
    assert whoami(world, "carol", "pa") == (200, "admin", "member")
    world.post("/v1/projects/pa/members", json={"subject": "alice", "role": "viewer"}, headers=ADMIN)
    assert whoami(world, "alice", "pa") == (200, "evaluator", "org:acme")      # raised by org_admin, never lowered


def test_derived_role_cannot_perform_admin_or_approver_actions(world, on):
    for who in ("alice", "bob"):       # derived evaluator
        h = hdr(who)
        assert world.post("/v1/projects/pa/members", json={"subject": who, "role": "admin"}, headers=h).status_code == 403
        assert world.get("/v1/projects/pa/members", headers=h).status_code == 403
        assert world.post("/v1/projects/pa/invitations", json={"email": "x@example.com", "role": "viewer"}, headers=h).status_code == 403
        assert world.post("/v1/projects/pa/datasets/00000000-0000-4000-8000-000000000009/approve", json={"evidence": "abc"}, headers=h).status_code == 403
        assert world.post("/v1/projects/pa/decisions/00000000-0000-4000-8000-000000000009/override",
                          json={"reason": "long enough reason"}, headers=h).status_code == 403
        assert world.get("/v1/projects/pa/audit", headers=h).status_code == 403
        assert world.get("/v1/projects/pa/access", headers=h).status_code == 403
    # evaluator-level data work is allowed
    assert world.post("/v1/projects/pa/datasets", json={"name": "d", "version": "1", "digest": "abcd", "n_cases": 1}, headers=hdr("bob")).status_code == 201
    assert world.post("/v1/projects/pa/datasets", json={"name": "d2", "version": "1", "digest": "abcd", "n_cases": 1}, headers=hdr("carol")).status_code == 403


def test_cross_org_isolation(world, engine, on):
    mkusers(engine, "dave")
    org_member(world, "globex", "dave", "org_admin")
    assert whoami(world, "dave", "pa")[0] == 403              # globex org_admin gives nothing on acme projects
    h = hdr("dave")
    assert world.get("/v1/orgs/acme/members", headers=h).status_code == 403
    assert world.post("/v1/orgs/acme/members", json={"subject": "bob"}, headers=h).status_code == 403
    assert world.post("/v1/orgs/acme/teams/red/members", json={"subject": "bob"}, headers=h).status_code == 403
    assert world.get("/v1/orgs/acme/teams/red/members", headers=h).status_code == 403


def test_join_guard_inconsistent_rows_give_nothing(world, engine, on):
    """Project in acme pointing at globex's team (and vice versa) must not grant team-derived access."""
    mkusers(engine, "carol")
    org_member(world, "globex", "carol", "member")
    team_member(world, "globex", "green", "carol", "team_admin")
    place(engine, "pa", org="acme", team="green", team_org="globex")           # team.org_id != project.org_id
    assert whoami(world, "carol", "pa")[0] == 403
    assert whoami(world, "bob", "pa")[0] == 403
    mkproject(world, engine, "pg", "globex")
    place(engine, "pg", org="globex", team="red", team_org="acme")             # project org globex, team from acme
    assert whoami(world, "bob", "pg")[0] == 403
    with Session(engine) as db:
        sources = {a["source"] for a in rolecomp.effective_accessors(db, _project(engine, "pg"))}
    assert sources == {"member"}                 # only the creator's explicit row; nothing derived


def _project(engine, slug):
    from sqlalchemy import select
    with Session(engine) as s:
        return s.scalar(select(Project).where(Project.slug == slug))


def test_project_without_team_gives_no_team_derived_access(world, engine, on):
    mkproject(world, engine, "pn", "acme")         # team_id NULL
    assert whoami(world, "bob", "pn")[0] == 403
    assert whoami(world, "carol", "pn")[0] == 403
    assert whoami(world, "alice", "pn") == (200, "evaluator", "org:acme")        # org_admin still applies to the org's projects


def test_team_delete_removes_derived_access(world, engine, on):
    assert whoami(world, "carol", "pa")[0] == 200
    with Session(engine) as s:
        s.execute(delete(Team).where(Team.slug == "red"))
        s.commit()
    assert whoami(world, "carol", "pa")[0] == 403
    assert whoami(world, "bob", "pa")[0] == 403


def test_org_membership_required_for_team_derived_access(world, engine, on):
    """A team_members row without the org row (e.g. left over) grants nothing."""
    with Session(engine) as s:
        s.execute(delete(OrgMember).where(OrgMember.subject == "carol"))
        s.commit()
    assert whoami(world, "carol", "pa")[0] == 403
    assert whoami(world, "bob", "pa")[0] == 200


def test_demotion_and_removal_apply_on_next_request(world, on):
    assert whoami(world, "bob", "pa") == (200, "evaluator", "team:red")
    team_member(world, "acme", "red", "bob", "member")
    assert whoami(world, "bob", "pa") == (200, "viewer", "team:red")
    assert world.delete("/v1/orgs/acme/teams/red/members/bob", headers=ADMIN).status_code == 200
    assert whoami(world, "bob", "pa")[0] == 403


def test_non_member_denial_text_unchanged(world, on):
    r = world.get("/v1/projects/pa", headers=hdr("dave"))
    assert (r.status_code, r.json()["detail"]) == (403, NOT_FOUND_OR_DENIED)
    r2 = world.get("/v1/projects/nope", headers=hdr("dave"))
    assert (r2.status_code, r2.json()["detail"]) == (403, NOT_FOUND_OR_DENIED)


@pytest.mark.parametrize("flag", ["on", "off"])
def test_list_projects_equals_project_access_set(world, engine, monkeypatch, flag):
    monkeypatch.setenv("ARG_ROLE_COMPOSITION", flag)
    mkproject(world, engine, "pb", "acme", "blue")
    mkproject(world, engine, "pn", "acme")
    mkproject(world, engine, "pg", "globex", "green")
    mkproject(world, engine, "pd")                                                     # default org
    world.post("/v1/projects/pd/members", json={"subject": "dave", "role": "viewer"}, headers=ADMIN)
    place(engine, "pg", org="globex", team="red", team_org="acme")                      # inconsistent on purpose
    slugs = ["pa", "pb", "pn", "pg", "pd"]
    for who in ("alice", "bob", "carol", "dave"):
        listed = {p["slug"] for p in world.get("/v1/projects", headers=hdr(who)).json()}
        accessible = {s for s in slugs if world.get(f"/v1/projects/{s}", headers=hdr(who)).status_code == 200}
        assert listed == accessible, (who, flag)
    if flag == "on":
        assert {p["slug"] for p in world.get("/v1/projects", headers=hdr("alice")).json()} == {"pa", "pb", "pn"}


def test_audit_via_on_derived_writes_only(world, engine, on):
    body = {"name": "d", "version": "1", "digest": "abcd", "n_cases": 1}
    assert world.post("/v1/projects/pa/datasets", json=body, headers=hdr("bob")).status_code == 201
    world.post("/v1/projects/pa/members", json={"subject": "dave", "role": "evaluator"}, headers=ADMIN)
    assert world.post("/v1/projects/pa/datasets", json={**body, "name": "d2"}, headers=hdr("dave")).status_code == 201
    assert world.post("/v1/projects/pa/datasets", json={**body, "name": "d3"}, headers=ADMIN).status_code == 201
    rows = {a.detail["name"]: a.detail for a in audits(engine, "dataset.create")}
    assert rows["d"]["via"] == "team:red"
    assert "via" not in rows["d2"] and "via" not in rows["d3"]


def test_access_endpoint_lists_effective_accessors(world, engine, on):
    world.post("/v1/projects/pa/members", json={"subject": "dave", "role": "approver"}, headers=ADMIN)
    r = world.get("/v1/projects/pa/access", headers=ADMIN)
    assert r.status_code == 200 and r.json()["composition"] == "on"
    got = {a["subject"]: (a["role"], a["source"]) for a in r.json()["accessors"]}
    assert got["alice"] == ("evaluator", "org:acme") and got["bob"] == ("evaluator", "team:red")
    assert got["carol"] == ("viewer", "team:red") and got["dave"] == ("approver", "member")
    # a project admin (explicit) can read it, a derived evaluator cannot
    world.post("/v1/projects/pa/members", json={"subject": "carol", "role": "admin"}, headers=ADMIN)
    assert world.get("/v1/projects/pa/access", headers=hdr("carol")).status_code == 200
    assert world.get("/v1/projects/pa/access", headers=hdr("bob")).status_code == 403


def test_access_endpoint_reflects_flag_off(world, monkeypatch):
    monkeypatch.setenv("ARG_ROLE_COMPOSITION", "off")
    r = world.get("/v1/projects/pa/access", headers=ADMIN).json()
    assert r["composition"] == "off" and all(a["source"] == "member" for a in r["accessors"])


def test_role_composition_diff_report(world, engine, monkeypatch):
    import importlib.util
    import pathlib
    path = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "role_composition_diff.py"
    spec = importlib.util.spec_from_file_location("rcd", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    world.post("/v1/projects/pa/members", json={"subject": "carol", "role": "approver"}, headers=ADMIN)
    monkeypatch.setenv("ARG_ROLE_COMPOSITION", "off")
    with Session(engine) as s:
        rows = {(r["project"], r["subject"]): r for r in mod.diff(s)}
    assert rows[("pa", "alice")]["new_role"] == "evaluator" and rows[("pa", "alice")]["old_role"] is None
    assert rows[("pa", "bob")]["source"] == "team:red"
    assert ("pa", "carol") not in rows            # explicit approver already above the derived viewer
    assert ("pa", "dave") not in rows


def test_role_composition_diff_reports_delegation_and_dormant_rows(world, engine):
    import importlib.util
    import pathlib

    spec = importlib.util.spec_from_file_location("rcd", pathlib.Path(__file__).resolve().parents[2] / "scripts" / "role_composition_diff.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mkusers(engine, "erin")
    with Session(engine) as s:
        s.add(TeamMember(team_id=s.scalar(select(Team.id).where(Team.slug == "red")), subject="erin", role=TeamRole.team_admin))
        s.commit()
        d = mod.delegation(s)
    assert [(r["team"], r["subject"]) for r in d["delegated_team_admins"]] == [("red", "bob")]
    assert [(r["team"], r["subject"], r["role"]) for r in d["dormant_team_rows"]] == [("red", "erin", "team_admin")]
