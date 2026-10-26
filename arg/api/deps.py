"""요청마다 쓰는 의존성: 인증된 주체, DB 세션, 프로젝트 접근 검사."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import Member, Project, Role
from .auth import Principal, has_role


def get_db(request: Request):
    db: Session = request.app.state.session_factory()
    try:
        yield db
    finally:
        db.close()


def get_principal(request: Request) -> Principal:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, "인증이 필요하다(Authorization: Bearer <token>)", headers={"WWW-Authenticate": "Bearer"})
    principal = request.app.state.auth.authenticate(token.strip())
    if principal is None:
        raise HTTPException(401, "토큰이 올바르지 않다", headers={"WWW-Authenticate": "Bearer"})
    return principal


@dataclass
class Ctx:
    project: Project
    principal: Principal
    role: Role
    db: Session


def project_access(min_role: Role) -> Callable[..., Ctx]:
    """/v1/projects/{slug}/... 라우트용. 프로젝트 멤버가 아니거나 역할이 모자라면 403(존재 여부를 흘리지 않는다)."""
    def dep(slug: str, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> Ctx:
        project = db.scalar(select(Project).where(Project.slug == slug))
        if project is None:
            raise HTTPException(404 if principal.platform_admin else 403, "프로젝트를 찾을 수 없거나 접근 권한이 없다")
        if principal.platform_admin:
            role = Role.admin
        else:
            member = db.scalar(select(Member).where(Member.project_id == project.id, Member.subject == principal.subject))
            role = member.role if member else None
        if role is None:     # 비멤버: 없는 프로젝트와 같은 메시지(존재 여부를 응답 문구로도 흘리지 않는다)
            raise HTTPException(403, "프로젝트를 찾을 수 없거나 접근 권한이 없다")
        if not has_role(role, min_role):
            raise HTTPException(403, f"이 작업에는 {min_role.value} 이상 권한이 필요하다")
        return Ctx(project, principal, role, db)
    return dep
