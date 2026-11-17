"""요청마다 쓰는 의존성: 인증된 주체, DB 세션, 프로젝트 접근 검사."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import Project, Role
from .auth import Principal, has_role
from .rolecomp import SOURCE_MEMBER, SOURCE_PLATFORM, effective_role


def get_db(request: Request):
    db: Session = request.app.state.session_factory()
    try:
        yield db
    finally:
        db.close()


PASSWORD_CHANGE_REQUIRED = "비밀번호를 먼저 변경해야 한다(임시 비밀번호로 로그인했다)"


def _resolve_principal(request: Request, allow_pending_password_change: bool) -> Principal:
    header = request.headers.get("authorization", "")
    # 헤더가 있으면 그것만 본다(쿠키 폴백 금지 — opus). 틀리면 그대로 401.
    if header:
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise HTTPException(401, "인증이 필요하다(Authorization: Bearer <token>)", headers={"WWW-Authenticate": "Bearer"})
        principal = request.app.state.auth.authenticate(token.strip())
        if principal is None:
            raise HTTPException(401, "토큰이 올바르지 않다", headers={"WWW-Authenticate": "Bearer"})
        request.state.auth_via = "bearer"
        return principal
    # 헤더가 없을 때만 세션 쿠키를 본다.
    from . import sessions as sess
    settings = request.app.state.settings
    cookie = request.cookies.get(sess.cookie_name(settings.insecure_cookies))
    if cookie:
        try:
            with request.app.state.session_factory() as db:
                user = sess.resolve_session(db, cookie)
        except Exception:
            user = None     # fail-closed: DB 오류 시 인증 거부
        if user is not None:
            request.state.auth_via = "cookie"
            # 임시 비밀번호로 로그인한 계정은 비밀번호를 바꾸기 전에는 변경 API·내 정보·로그아웃 외 모든 요청을 거부한다(#313).
            # 매 요청 User 행에서 읽으므로(캐시 금지) 변경 직후 바로 풀리고, 관리자가 다시 켜면 바로 막힌다.
            if bool(getattr(user, "must_change_password", False)):
                request.state.must_change_password = True
                if not allow_pending_password_change:
                    raise HTTPException(403, PASSWORD_CHANGE_REQUIRED, headers={"X-ARG-Password-Change": "required"})
            # platform_admin 은 매 요청 User 행에서 읽는다(캐시 금지 → 강등 즉시 반영).
            return Principal(user.subject, platform_admin=bool(user.platform_admin))
    raise HTTPException(401, "인증이 필요하다", headers={"WWW-Authenticate": "Bearer"})


def get_principal(request: Request) -> Principal:
    """일반 API 용. 비밀번호 변경이 필요한 세션은 403 으로 막는다."""
    return _resolve_principal(request, False)


def get_principal_pending_ok(request: Request) -> Principal:
    """/auth/me, 비밀번호 변경 API 용. 비밀번호 변경이 필요한 세션도 통과시킨다(그래야 변경할 수 있다)."""
    return _resolve_principal(request, True)


def check_browser_request(request: Request) -> None:
    """쿠키로 인증된 변경 요청에만 same-origin + JSON 검사(CSRF). Bearer/CI 는 면제."""
    if getattr(request.state, "auth_via", None) != "cookie":
        return      # Bearer 경로는 CSRF 면제
    sfs = request.headers.get("sec-fetch-site")
    if sfs is not None:
        ok = sfs in ("same-origin", "none")
    else:
        origin = request.headers.get("origin")
        ok = bool(origin) and origin.rstrip("/") == request.app.state.settings.public_origin
    if not ok:
        raise HTTPException(403, "교차 출처 요청이 거부되었다")
    ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if ctype != "application/json":
        raise HTTPException(403, "이 요청은 Content-Type: application/json 이어야 한다")


def browser_guard(request: Request, principal: Principal = Depends(get_principal)) -> Principal:
    check_browser_request(request)
    return principal


def browser_guard_pending_ok(request: Request, principal: Principal = Depends(get_principal_pending_ok)) -> Principal:
    """browser_guard 와 같되 비밀번호 변경 대기 세션도 통과시킨다(변경 API 용). 본문 검증보다 먼저 CSRF 를 막으려고 의존성으로 둔다."""
    check_browser_request(request)
    return principal


@dataclass
class Ctx:
    project: Project
    principal: Principal
    role: Role
    db: Session
    role_source: str = SOURCE_MEMBER      # platform | member | team:<slug> | org:<slug>


def project_access(min_role: Role) -> Callable[..., Ctx]:
    """/v1/projects/{slug}/... 라우트용. 프로젝트 멤버가 아니거나 역할이 모자라면 403(존재 여부를 흘리지 않는다)."""
    def dep(slug: str, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> Ctx:
        project = db.scalar(select(Project).where(Project.slug == slug))
        if project is None:
            raise HTTPException(404 if principal.platform_admin else 403, "프로젝트를 찾을 수 없거나 접근 권한이 없다")
        role, source = effective_role(db, principal, project)
        if role is None:     # 비멤버: 없는 프로젝트와 같은 메시지(존재 여부를 응답 문구로도 흘리지 않는다)
            raise HTTPException(403, "프로젝트를 찾을 수 없거나 접근 권한이 없다")
        if not has_role(role, min_role):
            raise HTTPException(403, f"이 작업에는 {min_role.value} 이상 권한이 필요하다")
        if source not in (SOURCE_PLATFORM, SOURCE_MEMBER):
            db.info["audit_via"] = source      # audit.record stamps `via` on writes done with a derived role
        return Ctx(project, principal, role, db, source)
    return dep
