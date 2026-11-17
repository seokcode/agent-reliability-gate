"""Authorization for org/team membership management (ADR-0002 amendment, #288).

Levels: platform (platform_admin), org_admin (org_members.role=org_admin of that org), team_admin (team_members.role=team_admin
of that team AND an org_members row in the team's org). DB API keys never manage orgs/teams.
Permission is decided BEFORE any existence check and every non-authorized caller gets the same 403, so the response
never tells whether an org or team exists. Only platform_admin sees 404.
"""
from __future__ import annotations

import logging

from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import OrgMember, OrgRole, Organization, Team, TeamMember, TeamRole, User
from .auth import Principal

FORBIDDEN_TEXT = "이 조직·팀을 관리할 권한이 없다"
PLATFORM, ORG_ADMIN, TEAM_ADMIN = "platform", "org_admin", "team_admin"


@dataclass(frozen=True)
class Actor:
    subject: str
    level: str

    @property
    def is_platform(self) -> bool:
        return self.level == PLATFORM

    @property
    def at_least_org_admin(self) -> bool:
        return self.level in (PLATFORM, ORG_ADMIN)

    def audit(self, detail: dict) -> dict:
        """Delegated (non-platform) writes carry `via` so reviewers can tell who acted with which authority."""
        return detail if self.is_platform else {**detail, "via": self.level}


_log = logging.getLogger("arg.tenancy")


def forbidden() -> HTTPException:
    return HTTPException(403, FORBIDDEN_TEXT)


def actor_for(db: Session, principal: Principal, org_slug: str, team_slug: str | None = None, lock: bool = False) -> Actor:
    """Resolve the caller's authority over `org_slug` (and `team_slug`), or raise the uniform 403.
    lock=True (write paths): hold a shared lock on the caller's own membership rows until commit, so a concurrent
    demotion/removal of the caller cannot interleave with this write (PostgreSQL FOR SHARE; no-op on SQLite)."""
    if principal.via_db_key:
        raise forbidden()
    if principal.platform_admin:
        return Actor(principal.subject, PLATFORM)
    q = (select(OrgMember.id).join(Organization, Organization.id == OrgMember.org_id)
         .where(Organization.slug == org_slug, OrgMember.subject == principal.subject, OrgMember.role == OrgRole.org_admin))
    is_org_admin = db.scalar(q.with_for_update(read=True, of=OrgMember) if lock else q)
    if is_org_admin is not None:
        return Actor(principal.subject, ORG_ADMIN)
    if team_slug is not None:
        tq = (select(TeamMember.id).join(Team, Team.id == TeamMember.team_id)
              .join(Organization, Organization.id == Team.org_id)
              .join(OrgMember, (OrgMember.org_id == Organization.id) & (OrgMember.subject == TeamMember.subject))
              .where(Organization.slug == org_slug, Team.slug == team_slug, TeamMember.subject == principal.subject,
                     TeamMember.role == TeamRole.team_admin))
        is_team_admin = db.scalar(tq.with_for_update(read=True, of=[TeamMember, OrgMember]) if lock else tq)
        if is_team_admin is not None:
            return Actor(principal.subject, TEAM_ADMIN)
    raise forbidden()


def require_known_user(db: Session, actor: Actor, subject: str) -> None:
    """Delegated admins may only add subjects that exist as User.subject (blocks pre-registering strings that a later
    login would inherit). platform_admin is exempt because file-token subjects have no User row."""
    if actor.is_platform:
        return
    if db.scalar(select(User.id).where(User.subject == subject)) is None:
        # Failed probes are logged (no subject value, only who tried) so subject enumeration by delegated admins is visible
        _log.warning("delegated add of unknown subject refused", extra={"event": "tenancy.unknown_subject", "actor": actor.subject})
        raise HTTPException(422, "존재하는 사용자(subject)만 추가할 수 있다")


def require_org_member(db: Session, org_id, subject: str) -> None:
    """A team row only grants anything together with an org_members row (rolecomp join guard). Refuse to create or move
    team rows for non-members so a dormant row cannot silently become live access when the subject later joins the org."""
    if db.scalar(select(OrgMember.id).where(OrgMember.org_id == org_id, OrgMember.subject == subject)) is None:
        raise HTTPException(422, "조직 멤버(org_members)인 subject 만 팀에 넣을 수 있다. 먼저 조직에 추가한다")
