"""Team and organization usage rollups across projects (#289, read only).

GET /v1/orgs/{org}/teams/{team}/usage   platform_admin, org_admin of the org, team_admin of the team (with org membership)
GET /v1/orgs/{org}/usage                platform_admin, org_admin of the org
Permission is decided before any existence check (uniform 403, see tenancy_authz); only platform_admin sees 404.
Projects are selected by `projects.org_id` and `projects.team_id`; a team row that belongs to another org never matches.
Records and aggregation are the same as GET /v1/projects/{slug}/usage (arg.usage), so cost stays null/partial when a price is unknown.
`project_team` is the project's registered team (projects.team_id), unlike the result-tag group `team` (tags.team).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import usage as us
from ..db.models import EvaluationRun, Organization, Project, RunStatus, Team
from .auth import Principal
from .deps import get_db, get_principal
from .tenancy_authz import actor_for

router = APIRouter(prefix="/v1", tags=["usage"])

NOTE = "저장된 결과 요약 기준. 비용이 '모름'이면 가격이 등록되지 않은 모델의 실행이 있다(0원이 아님)."
TEAM_GROUPS = ("project",)
ORG_GROUPS = ("project", "project_team")


def _report(db: Session, scope: dict, projects, group: str, default_group: tuple, extra_groups: tuple,
            since: str | None, until: str | None, limit: int) -> dict:
    """Aggregate the newest `limit` successful runs across `projects` (rows of (Project, team slug or None))."""
    try:
        group_by = us.parse_groups(group, default_group)
        t_since, t_until = us.parse_window(since, until)
        n = us.clamp_limit(limit)
        by_id = {p.id: (p.slug, team_slug) for p, team_slug in projects}
        q = (select(EvaluationRun).where(EvaluationRun.project_id.in_(by_id), EvaluationRun.status == RunStatus.succeeded,
                                         EvaluationRun.result_summary.is_not(None))
             .order_by(EvaluationRun.created_at.desc()).limit(n)) if by_id else None
        runs, skipped = us.records_from_runs(db.scalars(q) if q is not None else [], lambda r: {
            "project": by_id[r.project_id][0], "project_team": by_id[r.project_id][1] or us.NO_TEAM})
        rows = us.aggregate(runs, group_by, t_since, t_until, extra_groups)
    except us.UsageError as e:
        raise HTTPException(422, str(e))
    return {**scope, "projects": sorted(slug for slug, _ in by_id.values()), "group_by": list(group_by), "groups": rows,
            "runs_considered": len(runs), "skipped_runs": skipped, "limit": n, "note": NOTE}


def _require_groups(group: str, allowed: tuple, default: tuple) -> None:
    """Reject group keys this scope does not offer (the shared names team/agent/model/requester/api_key stay valid)."""
    bad = [g for g in us.parse_groups(group, default) if g in ("project", "project_team") and g not in allowed]
    if bad:
        raise HTTPException(422, f"이 범위에서는 {bad} 로 묶을 수 없다")


@router.get("/orgs/{org}/teams/{team}/usage")
def team_usage(org: str, team: str, group: str = "project", since: str | None = None, until: str | None = None, limit: int = 500,
               principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    """Usage of every project assigned to this team (projects.team_id) within this org."""
    actor_for(db, principal, org, team)
    org_row = db.scalar(select(Organization).where(Organization.slug == org))
    if org_row is None:
        raise HTTPException(404, "조직을 찾을 수 없다")
    team_row = db.scalar(select(Team).where(Team.org_id == org_row.id, Team.slug == team))
    if team_row is None:
        raise HTTPException(404, f"팀 '{team}' 를 이 조직에서 찾을 수 없다")
    _require_groups(group, TEAM_GROUPS, ("project",))
    ps = db.scalars(select(Project).where(Project.team_id == team_row.id, Project.org_id == org_row.id)).all()
    return _report(db, {"org": org, "team": team}, [(p, team) for p in ps], group, ("project",), TEAM_GROUPS, since, until, limit)


@router.get("/orgs/{org}/usage")
def org_usage(org: str, group: str = "project_team", since: str | None = None, until: str | None = None, limit: int = 500,
              principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    """Usage of every project in this org; `project_team` groups by the project's registered team."""
    actor_for(db, principal, org)
    org_row = db.scalar(select(Organization).where(Organization.slug == org))
    if org_row is None:
        raise HTTPException(404, "조직을 찾을 수 없다")
    # The team join also requires the same org, so a stray team row from another org is shown as "no team", never leaked.
    q = (select(Project, Team.slug).outerjoin(Team, (Team.id == Project.team_id) & (Team.org_id == Project.org_id))
         .where(Project.org_id == org_row.id))
    return _report(db, {"org": org}, [(p, t) for p, t in db.execute(q)], group, ("project_team",), ORG_GROUPS, since, until, limit)
