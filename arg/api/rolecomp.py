"""Effective project role = max(explicit Member role, capped derived role) (ADR-0002 amendment, #288).

Derived roles come from organization / team membership and can never exceed DERIVED_ROLE_CAP. approver and admin are
only ever granted through an explicit `Member` row, so they stay visible in list_members and revocable.

Mapping (only when ARG_ROLE_COMPOSITION=on and the caller is not a DB API key):
  org_admin of project.org                    -> evaluator   source "org:<org slug>"
  org member                                  -> nothing
  team_admin of project.team                  -> evaluator   source "team:<team slug>"
  team member of project.team                 -> viewer      source "team:<team slug>"
Team-derived roles count only if the subject also has an org_members row in the team's org AND team.org_id equals
project.org_id (join guard: FKs alone do not enforce that consistency).

No caching: every call reads the DB so a demotion or removal applies on the next request.
"""
from __future__ import annotations

import os

from sqlalchemy import String, and_, cast, exists, literal_column, or_, select, union_all
from sqlalchemy.orm import Session

from ..db.models import Member, OrgMember, OrgRole, Organization, Project, Role, Team, TeamMember, TeamRole
from .auth import ROLE_ORDER, Principal

DERIVED_ROLE_CAP = Role.evaluator
SOURCE_PLATFORM = "platform"
SOURCE_MEMBER = "member"
_ENV = "ARG_ROLE_COMPOSITION"
_TIE_ORDER = {"member": 0, "org": 1, "team": 2}     # on equal rank the more explicit source is reported


def composition_enabled() -> bool:
    """Read per call (not at import) so a flag flip or a test toggle applies immediately. Anything but 'on' is off."""
    return os.environ.get(_ENV, "off").strip().lower() == "on"


def _cap(role: Role) -> Role:
    return role if ROLE_ORDER[role] <= ROLE_ORDER[DERIVED_ROLE_CAP] else DERIVED_ROLE_CAP


def _derive(kind: str, role: str) -> Role | None:
    if kind == "org":
        return _cap(Role.evaluator) if role == OrgRole.org_admin.value else None
    if kind == "team":
        return _cap(Role.evaluator if role == TeamRole.team_admin.value else Role.viewer)
    return None


def _candidates(project: Project, subject: str | None, derived: bool):
    """One UNION ALL select of (subject, kind, role, source) rows that could grant a role on `project`."""
    def lit(v):
        return literal_column(f"'{v}'", String)

    parts = [select(Member.subject.label("subject"), lit("member").label("kind"), cast(Member.role, String).label("role"),
                    lit("").label("source")).where(Member.project_id == project.id)]
    if subject is not None:
        parts[0] = parts[0].where(Member.subject == subject)
    if derived:
        org = (select(OrgMember.subject, lit("org"), cast(OrgMember.role, String), Organization.slug)
               .join(Organization, Organization.id == OrgMember.org_id)
               .where(OrgMember.org_id == project.org_id, OrgMember.role == OrgRole.org_admin))
        parts.append(org.where(OrgMember.subject == subject) if subject is not None else org)
        if project.team_id is not None:
            team = (select(TeamMember.subject, lit("team"), cast(TeamMember.role, String), Team.slug)
                    .join(Team, Team.id == TeamMember.team_id)
                    .join(OrgMember, and_(OrgMember.org_id == Team.org_id, OrgMember.subject == TeamMember.subject))
                    .where(TeamMember.team_id == project.team_id, Team.org_id == project.org_id))
            parts.append(team.where(TeamMember.subject == subject) if subject is not None else team)
    return union_all(*parts)


def _source(kind: str, slug: str) -> str:
    return SOURCE_MEMBER if kind == "member" else f"{kind}:{slug}"


def _pick(rows) -> tuple[Role | None, str | None]:
    best: tuple[int, int, Role, str] | None = None
    for kind, role, slug in rows:
        r = Role(role) if kind == "member" else _derive(kind, role)
        if r is None:
            continue
        key = (ROLE_ORDER[r], -_TIE_ORDER[kind])
        if best is None or key > best[:2]:
            best = (*key, r, _source(kind, slug))
    return (best[2], best[3]) if best else (None, None)


def effective_role(db: Session, principal: Principal, project: Project) -> tuple[Role | None, str | None]:
    """Return (role, source) for `principal` on `project`, using exactly one query for non-platform callers."""
    if principal.platform_admin:
        return Role.admin, SOURCE_PLATFORM
    derived = composition_enabled() and not principal.via_db_key     # DB API keys: explicit Member only
    rows = db.execute(_candidates(project, principal.subject, derived)).all()
    return _pick((k, r, s) for _, k, r, s in rows)


def effective_accessors(db: Session, project: Project, composition: bool | None = None) -> list[dict]:
    """Every subject with access to `project`: [{subject, role, source}] sorted by subject.
    `composition` overrides the flag (used by the read-only diff report); None follows ARG_ROLE_COMPOSITION."""
    on = composition_enabled() if composition is None else composition
    rows = db.execute(_candidates(project, None, on)).all()
    by_subject: dict[str, list] = {}
    for subject, kind, role, slug in rows:
        by_subject.setdefault(subject, []).append((kind, role, slug))
    out = []
    for subject in sorted(by_subject):
        role, source = _pick(by_subject[subject])
        if role is not None:
            out.append({"subject": subject, "role": role.value, "source": source})
    return out


def accessible_projects_clause(principal: Principal):
    """WHERE clause selecting the projects `principal` can reach with at least viewer (same rules as effective_role)."""
    subject = principal.subject
    clauses = [exists().where(Member.project_id == Project.id, Member.subject == subject)]
    if composition_enabled() and not principal.via_db_key:
        clauses.append(exists().where(OrgMember.org_id == Project.org_id, OrgMember.subject == subject,
                                      OrgMember.role == OrgRole.org_admin))
        clauses.append(exists().where(
            TeamMember.team_id == Project.team_id, TeamMember.subject == subject,
            Team.id == TeamMember.team_id, Team.org_id == Project.org_id,
            OrgMember.org_id == Team.org_id, OrgMember.subject == TeamMember.subject))
    return or_(*clauses)
