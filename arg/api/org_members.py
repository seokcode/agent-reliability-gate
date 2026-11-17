"""Organization membership API (ADR-0002 amendment, #288): list / add / remove `/v1/orgs/{org}/members`.

- Granting or changing org_admin, and removing an org_admin: platform_admin only.
- org_admin may add and remove plain members of their own org; delegated callers may only add existing User.subject values.
- Removing an org member deletes that subject's team_members rows in the org's teams in the same transaction,
  with one audit record per deleted row, so team-derived access ends together with org membership.
- Idempotent: a call that changes nothing writes no audit record.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db.models import Organization, OrgMember, OrgRole, Team, TeamMember
from . import audit
from .auth import Principal
from .deps import get_db, get_principal
from .tenancy_authz import actor_for, forbidden, require_known_user

router = APIRouter(prefix="/v1", tags=["tenancy"])


class OrgMemberIn(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    role: OrgRole = OrgRole.member


def _org(db: Session, slug: str) -> Organization:
    o = db.scalar(select(Organization).where(Organization.slug == slug))
    if o is None:
        raise HTTPException(404, "조직을 찾을 수 없다")
    return o


def _row(db: Session, org_id, subject: str) -> OrgMember | None:
    return db.scalar(select(OrgMember).where(OrgMember.org_id == org_id, OrgMember.subject == subject).with_for_update())


@router.get("/orgs/{org}/members")
def list_org_members(org: str, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    actor_for(db, principal, org)
    o = _org(db, org)
    rows = db.scalars(select(OrgMember).where(OrgMember.org_id == o.id).order_by(OrgMember.subject))
    return [{"subject": m.subject, "role": m.role.value} for m in rows]


@router.post("/orgs/{org}/members")
def add_org_member(org: str, body: OrgMemberIn, response: Response, principal: Principal = Depends(get_principal),
                   db: Session = Depends(get_db)):
    actor = actor_for(db, principal, org, lock=True)
    o = _org(db, org)
    if not actor.is_platform and body.role == OrgRole.org_admin:
        raise forbidden()
    m = _row(db, o.id, body.subject)
    if m is not None and m.role == body.role:
        return {"subject": body.subject, "role": body.role.value, "changed": False}
    if not actor.is_platform and m is not None:      # an existing org_admin row can only be changed by platform_admin
        raise forbidden()
    require_known_user(db, actor, body.subject)
    created = m is None
    old_role = None if created else m.role.value
    if created:
        db.add(OrgMember(org_id=o.id, subject=body.subject, role=body.role))
    else:
        m.role = body.role
    audit.record(db, principal.subject, "org.member.add" if created else "org.member.role", "org_member", body.subject, None,
                 actor.audit({"org": o.slug, "role": body.role.value, "old_role": old_role}))
    try:
        db.commit()
    except IntegrityError:      # concurrent insert of the same (org, subject): the other request wrote the audit record
        db.rollback()
        return {"subject": body.subject, "role": body.role.value, "changed": False}
    response.status_code = 201 if created else 200
    return {"subject": body.subject, "role": body.role.value, "changed": True}


@router.delete("/orgs/{org}/members/{subject}")
def remove_org_member(org: str, subject: str, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    actor = actor_for(db, principal, org, lock=True)
    o = _org(db, org)
    m = _row(db, o.id, subject)
    if m is not None and not actor.is_platform and m.role == OrgRole.org_admin:
        raise forbidden()
    # Team rows are removed even when no org_members row exists, so rows left inert by earlier removals get cleaned up.
    team_rows = list(db.execute(
        select(TeamMember, Team.slug).join(Team, Team.id == TeamMember.team_id)
        .where(Team.org_id == o.id, TeamMember.subject == subject).with_for_update(of=TeamMember)).all())
    if m is None and not team_rows:
        return {"subject": subject, "changed": False, "removed_team_memberships": 0}
    for tm, team_slug in team_rows:
        db.execute(delete(TeamMember).where(TeamMember.id == tm.id))
        audit.record(db, principal.subject, "team.member.remove", "team_member", subject, None,
                     actor.audit({"org": o.slug, "team": team_slug, "role": tm.role.value, "reason": "org_member_removed"}))
    if m is not None:
        db.execute(delete(OrgMember).where(OrgMember.id == m.id))
        audit.record(db, principal.subject, "org.member.remove", "org_member", subject, None,
                     actor.audit({"org": o.slug, "role": m.role.value, "removed_team_memberships": len(team_rows)}))
    db.commit()
    return {"subject": subject, "changed": True, "removed_team_memberships": len(team_rows)}
