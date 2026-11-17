"""Read-only report: who gains what if ARG_ROLE_COMPOSITION is turned on (#288).

Usage: ARG_DATABASE_URL=... python scripts/role_composition_diff.py [--json]

For every project it compares the explicit-members-only access set (today's behavior) with the composed set
(explicit + org/team derived, capped at evaluator) and prints only the differences: new accessors and raised roles.
Nothing is written. Run it before flipping the flag; an unexpected line usually means a stray team_members/org_members row.
"""
from __future__ import annotations

import argparse
import json
import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from arg.api.rolecomp import effective_accessors
from arg.api.auth import ROLE_ORDER
from arg.db.models import OrgMember, Organization, Project, Role, Team, TeamMember, TeamRole
from arg.db.session import make_engine


def diff(db: Session) -> list[dict]:
    out = []
    for p in db.scalars(select(Project).order_by(Project.slug)):
        before = {a["subject"]: a for a in effective_accessors(db, p, composition=False)}
        for a in effective_accessors(db, p, composition=True):
            old = before.get(a["subject"])
            if old is None or ROLE_ORDER[Role(a["role"])] > ROLE_ORDER[Role(old["role"])]:
                out.append({"project": p.slug, "subject": a["subject"], "old_role": old["role"] if old else None,
                            "new_role": a["role"], "source": a["source"]})
    return out


def delegation(db: Session) -> dict:
    """Team rows independent of the flag: team_admins with an org row hold delegated team management right now;
    team rows without an org row are dormant (grant nothing; new ones can no longer be created, security review L1)."""
    has_org = (select(OrgMember.id).where(OrgMember.org_id == Team.org_id, OrgMember.subject == TeamMember.subject)
               .correlate(Team, TeamMember).exists())
    base = (select(Organization.slug, Team.slug, TeamMember.subject, TeamMember.role)
            .join(Team, Team.id == TeamMember.team_id).join(Organization, Organization.id == Team.org_id)
            .order_by(Organization.slug, Team.slug, TeamMember.subject))
    as_rows = lambda q: [{"org": o, "team": t, "subject": sub, "role": r.value} for o, t, sub, r in db.execute(q)]
    return {"delegated_team_admins": as_rows(base.where(TeamMember.role == TeamRole.team_admin, has_org)),
            "dormant_team_rows": as_rows(base.where(~has_org))}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)
    engine = make_engine()
    with Session(engine) as db:
        rows, dele = diff(db), delegation(db)
    if args.json:
        print(json.dumps({"project_access": rows, **dele}, ensure_ascii=False, indent=2))
        return 0
    for title, key in (("team_admins with delegated team management (active now, flag-independent)", "delegated_team_admins"),
                       ("dormant team rows without org membership (grant nothing)", "dormant_team_rows")):
        print(f"{title}: {len(dele[key])}")
        for d in dele[key]:
            print(f"  {d['org']}/{d['team']:<20} {d['subject']:<28} {d['role']}")
    print()
    if not rows:
        print("no changes: enabling role composition would not change anyone's access")
    else:
        print(f"{'project':<24} {'subject':<28} {'old':<10} {'new':<10} source")
        for r in rows:
            print(f"{r['project']:<24} {r['subject']:<28} {(r['old_role'] or '-'):<10} {r['new_role']:<10} {r['source']}")
        print(f"\n{len(rows)} grant(s) would be added or raised. Nothing was changed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
