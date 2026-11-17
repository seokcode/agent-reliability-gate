"""Organization / team overlay API (#28, ADR-0001/0002/0003).

Authorization: org/team creation and project-team assignment are platform_admin only. Team membership and moves also
accept org_admin / team_admin as defined in tenancy_authz (ADR-0002 amendment). Every effective write is audited once;
repeating a write that changes nothing writes no audit record.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db.models import Organization, Project, Team, TeamMember, TeamRole
from . import audit
from .auth import Principal
from .deps import get_db, get_principal
from .schemas import SLUG
from .tenancy_authz import actor_for, forbidden, require_known_user, require_org_member

router = APIRouter(prefix="/v1", tags=["tenancy"])


class OrgIn(BaseModel):
    slug: str = Field(pattern=SLUG)
    name: str = Field(min_length=1, max_length=200)


class TeamMemberIn(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    role: TeamRole = TeamRole.member


class TeamMoveIn(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    from_team: str = Field(pattern=SLUG)
    to_team: str = Field(pattern=SLUG)


class ProjectTeamIn(BaseModel):
    team: str | None = Field(default=None, pattern=SLUG, description="팀 slug(프로젝트의 조직 안). null 이면 팀 배정 해제")


def require_platform_admin(principal: Principal = Depends(get_principal)) -> Principal:
    if not principal.platform_admin:
        raise HTTPException(403, "조직·팀 관리에는 플랫폼 관리자 권한이 필요하다")
    return principal


def _iso(x):
    return x.isoformat() if x else None


def org_out(o: Organization) -> dict:
    return {"id": str(o.id), "slug": o.slug, "name": o.name, "created_at": _iso(o.created_at)}


def team_out(t: Team, org_slug: str) -> dict:
    return {"id": str(t.id), "org": org_slug, "slug": t.slug, "name": t.name, "created_at": _iso(t.created_at)}


def _org(db: Session, slug: str) -> Organization:
    o = db.scalar(select(Organization).where(Organization.slug == slug))
    if o is None:
        raise HTTPException(404, "조직을 찾을 수 없다")
    return o


def _team(db: Session, org: Organization, slug: str) -> Team:
    t = db.scalar(select(Team).where(Team.org_id == org.id, Team.slug == slug))
    if t is None:
        raise HTTPException(404, f"팀 '{slug}' 를 이 조직에서 찾을 수 없다")
    return t


def _membership(db: Session, team_id, subject: str, lock: bool = False) -> TeamMember | None:
    q = select(TeamMember).where(TeamMember.team_id == team_id, TeamMember.subject == subject)
    return db.scalar(q.with_for_update() if lock else q)


@router.post("/orgs", status_code=201)
def create_org(body: OrgIn, principal: Principal = Depends(require_platform_admin), db: Session = Depends(get_db)):
    if db.scalar(select(Organization).where(Organization.slug == body.slug)):
        raise HTTPException(409, "같은 slug 의 조직이 이미 있다")
    o = Organization(slug=body.slug, name=body.name)
    db.add(o)
    db.flush()
    audit.record(db, principal.subject, "org.create", "organization", o.id, None, {"slug": o.slug})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "같은 slug 의 조직이 이미 있다")
    return org_out(o)


@router.get("/orgs")
def list_orgs(_: Principal = Depends(require_platform_admin), db: Session = Depends(get_db)):
    return [org_out(o) for o in db.scalars(select(Organization).order_by(Organization.slug))]


@router.post("/orgs/{org}/teams", status_code=201)
def create_team(org: str, body: OrgIn, principal: Principal = Depends(require_platform_admin), db: Session = Depends(get_db)):
    o = _org(db, org)
    if db.scalar(select(Team).where(Team.org_id == o.id, Team.slug == body.slug)):
        raise HTTPException(409, "같은 slug 의 팀이 이미 있다")
    t = Team(org_id=o.id, slug=body.slug, name=body.name)
    db.add(t)
    db.flush()
    audit.record(db, principal.subject, "team.create", "team", t.id, None, {"org": o.slug, "slug": t.slug})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "같은 slug 의 팀이 이미 있다")
    return team_out(t, o.slug)


@router.get("/orgs/{org}/teams")
def list_teams(org: str, _: Principal = Depends(require_platform_admin), db: Session = Depends(get_db)):
    o = _org(db, org)
    return [team_out(t, o.slug) for t in db.scalars(select(Team).where(Team.org_id == o.id).order_by(Team.slug))]


@router.get("/orgs/{org}/teams/{team}/members")
def list_team_members(org: str, team: str, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    actor_for(db, principal, org, team)
    t = _team(db, _org(db, org), team)
    rows = db.scalars(select(TeamMember).where(TeamMember.team_id == t.id).order_by(TeamMember.subject))
    return [{"subject": m.subject, "role": m.role.value} for m in rows]


@router.post("/orgs/{org}/teams/{team}/members")
def add_team_member(org: str, team: str, body: TeamMemberIn, response: Response,
                    principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    """멱등: 이미 같은 역할로 있으면 200 changed=false(감사 없음). 새로 만들면 201, 역할만 바뀌면 200 changed=true.

    org_admin 이상: 전체. team_admin: 자기 팀에 role=member 만 추가(team_admin 부여·기존 team_admin 변경 불가)."""
    actor = actor_for(db, principal, org, team, lock=True)
    o = _org(db, org)
    t = _team(db, o, team)
    if not actor.at_least_org_admin and body.role != TeamRole.member:
        raise forbidden()
    m = _membership(db, t.id, body.subject, lock=True)
    if m is not None and m.role == body.role:
        return {"subject": body.subject, "role": body.role.value, "changed": False}
    if not actor.at_least_org_admin and m is not None and m.role == TeamRole.team_admin:
        raise forbidden()
    require_known_user(db, actor, body.subject)
    require_org_member(db, o.id, body.subject)
    created = m is None
    old_role = None if created else m.role.value
    if created:
        db.add(TeamMember(team_id=t.id, subject=body.subject, role=body.role))
    else:
        m.role = body.role
    audit.record(db, principal.subject, "team.member.add" if created else "team.member.role", "team_member", body.subject, None,
                 actor.audit({"org": o.slug, "team": t.slug, "role": body.role.value, "old_role": old_role}))
    try:
        db.commit()
    except IntegrityError:      # concurrent insert of the same (team, subject): the other request wrote the audit record
        db.rollback()
        return {"subject": body.subject, "role": body.role.value, "changed": False}
    response.status_code = 201 if created else 200
    return {"subject": body.subject, "role": body.role.value, "changed": True}


@router.delete("/orgs/{org}/teams/{team}/members/{subject}")
def remove_team_member(org: str, team: str, subject: str, principal: Principal = Depends(get_principal),
                       db: Session = Depends(get_db)):
    """멱등: 없는 멤버를 지워도 200 changed=false(감사 없음). team_admin 은 role=member 만 제거할 수 있다."""
    actor = actor_for(db, principal, org, team, lock=True)
    o = _org(db, org)
    t = _team(db, o, team)
    m = _membership(db, t.id, subject, lock=True)
    if m is None:
        return {"subject": subject, "changed": False}
    if not actor.at_least_org_admin and m.role == TeamRole.team_admin:
        raise forbidden()
    role = m.role.value
    db.execute(delete(TeamMember).where(TeamMember.id == m.id))
    audit.record(db, principal.subject, "team.member.remove", "team_member", subject, None, actor.audit({"org": o.slug, "team": t.slug, "role": role}))
    db.commit()
    return {"subject": subject, "changed": True}


@router.post("/orgs/{org}/team-moves")
def move_team_member(org: str, body: TeamMoveIn, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    """한 트랜잭션으로 from_team 에서 빼고 to_team 에 넣는다(역할 유지). 같은 조직 안에서만 가능.

    멱등: 이미 to_team 에만 있으면 changed=false(감사 없음). 어느 쪽에도 없으면 404. 실제 변경 1건당 감사 1건."""
    actor = actor_for(db, principal, org, lock=True)
    if not actor.at_least_org_admin:      # ADR-0002 rule 1: team_admin cannot move (cross-team operation)
        raise forbidden()
    if body.from_team == body.to_team:
        raise HTTPException(422, "from_team 과 to_team 이 같다")
    o = _org(db, org)
    src, dst = _team(db, o, body.from_team), _team(db, o, body.to_team)
    in_src = _membership(db, src.id, body.subject, lock=True)
    in_dst = _membership(db, dst.id, body.subject, lock=True)
    if in_src is None:
        if in_dst is not None:
            return {"subject": body.subject, "from_team": src.slug, "to_team": dst.slug, "changed": False}
        raise HTTPException(404, "이 subject 는 from_team 에도 to_team 에도 속하지 않는다")
    role = in_src.role
    if in_dst is None:
        require_org_member(db, o.id, body.subject)      # do not carry a dormant row into another team
    db.execute(delete(TeamMember).where(TeamMember.id == in_src.id))
    if in_dst is None:
        db.add(TeamMember(team_id=dst.id, subject=body.subject, role=role))
    audit.record(db, principal.subject, "team.member.move", "team_member", body.subject, None,
                 actor.audit({"org": o.slug, "from_team": src.slug, "to_team": dst.slug, "role": role.value}))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"subject": body.subject, "from_team": src.slug, "to_team": dst.slug, "changed": False}
    return {"subject": body.subject, "from_team": src.slug, "to_team": dst.slug, "changed": True}


@router.put("/projects/{slug}/team")
def assign_project_team(slug: str, body: ProjectTeamIn, principal: Principal = Depends(require_platform_admin),
                        db: Session = Depends(get_db)):
    """프로젝트를 자기 조직의 팀에 배정(또는 null 로 해제). 다른 조직의 팀은 배정할 수 없다. 멱등."""
    p = db.scalar(select(Project).where(Project.slug == slug))
    if p is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없다")
    org = db.get(Organization, p.org_id)
    new_id = None
    if body.team is not None:
        new_id = _team(db, org, body.team).id
    if p.team_id == new_id:
        return {"project": p.slug, "org": org.slug, "team": body.team, "changed": False}
    old = db.get(Team, p.team_id) if p.team_id else None
    p.team_id = new_id
    audit.record(db, principal.subject, "project.team", "project", p.id, p.id,
                 {"org": org.slug, "old_team": old.slug if old else None, "new_team": body.team})
    db.commit()
    return {"project": p.slug, "org": org.slug, "team": body.team, "changed": True}
