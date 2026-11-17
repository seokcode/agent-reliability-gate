"""Shared setup for role-composition tests: users, orgs/teams, memberships, project placement (direct DB where no API exists)."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from arg.db.models import AuditLog, Organization, Project, Team, User

from .conftest import hdr

ADMIN = hdr("admin")
NOT_FOUND_OR_DENIED = "프로젝트를 찾을 수 없거나 접근 권한이 없다"


def mkusers(engine, *subjects):
    with Session(engine) as s:
        for sub in subjects:
            if s.scalar(select(User.id).where(User.subject == sub)) is None:
                s.add(User(subject=sub))
        s.commit()


def mkorg(api, slug, *teams):
    assert api.post("/v1/orgs", json={"slug": slug, "name": slug}, headers=ADMIN).status_code == 201
    for t in teams:
        assert api.post(f"/v1/orgs/{slug}/teams", json={"slug": t, "name": t}, headers=ADMIN).status_code == 201


def org_member(api, org, subject, role="member"):
    r = api.post(f"/v1/orgs/{org}/members", json={"subject": subject, "role": role}, headers=ADMIN)
    assert r.status_code in (200, 201), r.text


def team_member(api, org, team, subject, role="member"):
    r = api.post(f"/v1/orgs/{org}/teams/{team}/members", json={"subject": subject, "role": role}, headers=ADMIN)
    assert r.status_code in (200, 201), r.text


def mkproject(api, engine, slug, org=None, team=None):
    """Create project via API (default org), then place it in `org`/`team` directly (no API moves a project between orgs)."""
    assert api.post("/v1/projects", json={"slug": slug, "name": slug}, headers=ADMIN).status_code == 201
    place(engine, slug, org, team)


def place(engine, slug, org=None, team=None, team_org=None):
    """Set project org/team. `team_org` lets a test build an inconsistent row (team from another org)."""
    with Session(engine) as s:
        p = s.scalar(select(Project).where(Project.slug == slug))
        if org is not None:
            p.org_id = s.scalar(select(Organization.id).where(Organization.slug == org))
        if team is not None:
            t_org = s.scalar(select(Organization.id).where(Organization.slug == (team_org or org)))
            p.team_id = s.scalar(select(Team.id).where(Team.org_id == t_org, Team.slug == team))
        s.commit()


def whoami(api, who, slug):
    r = api.get(f"/v1/projects/{slug}", headers=hdr(who))
    if r.status_code != 200:
        return r.status_code, None, None
    return 200, r.json()["my_role"], r.json()["role_source"]


def audits(engine, action=None):
    with Session(engine) as s:
        q = select(AuditLog).order_by(AuditLog.created_at)
        if action:
            q = q.where(AuditLog.action == action)
        return list(s.scalars(q))
