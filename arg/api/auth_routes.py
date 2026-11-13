"""자체 이메일/비밀번호 로그인 엔드포인트(#83): /auth/login, /auth/logout, /auth/me.

보안(opus 리뷰): 사용자 열거 방지(없는 사용자/틀린 비번 동일 401 + 더미 scrypt), 로그인마다 새 세션(고정 방지),
응답 Cache-Control: no-store, 비번·토큰 미로깅, 감사 로그(이메일 해시/IP). 쿠키는 sessions 모듈이 관리.
"""
from __future__ import annotations

import hashlib
import ipaddress

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import User
from . import audit
from . import passwords as pw
from . import sessions as sess
from .deps import get_db, get_principal

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


def _norm(email: str) -> str:
    return email.strip().lower()


def _email_hash(email: str) -> str:
    return hashlib.sha256(_norm(email).encode("utf-8")).hexdigest()[:16]   # 감사용(원문 비노출)


def _client_ip(request: Request) -> str:
    """잠금·감사에 쓰는 클라이언트 IP. 신뢰 프록시 뒤에서는 uvicorn 이 X-Forwarded-For 로 채운 값이다.
    IP 형식이 아니면(위조된 임의 문자열 등) 하나의 고정 버킷으로 센다 — 잠금 키·감사 기록이 임의로 불어나지 않게."""
    host = request.client.host if request.client else ""
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return "invalid"


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    settings = request.app.state.settings
    limiter = getattr(request.app.state, "login_limiter", None)
    ip = _client_ip(request)
    email_norm = _norm(body.email)
    # brute-force 보호(#126): scrypt 검증 '전에' 한도 초과를 차단한다(CPU 부하·무차별 추측 방지).
    # 열거 방지: 429 는 (ip,email) 실패 누적 기준이라 이메일 존재 여부를 드러내지 않는다.
    if limiter is not None:
        wait = limiter.retry_after(ip, email_norm)
        if wait > 0:
            audit.record(db, _email_hash(body.email), "auth.login.ratelimited", "session", detail={"ip": ip})
            db.commit()
            raise HTTPException(429, "로그인 시도가 너무 많다. 잠시 후 다시 시도하라",
                                headers={"Retry-After": str(wait)})
    user = db.scalar(select(User).where(User.email_normalized == email_norm))
    # 사용자 열거 방지: 없는 사용자에도 더미 scrypt 로 시간을 맞추고 동일 응답.
    ok = False
    if user is not None and user.password_hash:
        ok = pw.verify_password(body.password, user.password_hash)
    else:
        pw.dummy_verify()
    if not ok or user is None:
        if limiter is not None:
            limiter.record_failure(ip, email_norm)
        audit.record(db, _email_hash(body.email), "auth.login.fail", "session", detail={"ip": ip})
        db.commit()
        raise HTTPException(401, "이메일 또는 비밀번호가 올바르지 않다")
    if limiter is not None:
        limiter.reset(ip, email_norm)
    token = sess.issue_session(db, user, settings.session_ttl_seconds)
    audit.record(db, user.subject, "auth.login.ok", "session", detail={"ip": ip})
    db.commit()
    resp = JSONResponse({"subject": user.subject, "email": user.email, "platform_admin": bool(user.platform_admin)},
                        headers={"Cache-Control": "no-store"})
    sess.set_cookie(resp, token, settings.insecure_cookies, settings.session_ttl_seconds)
    return resp


@router.post("/logout")
def logout(request: Request, db: Session = Depends(get_db)):
    settings = request.app.state.settings
    cookie = request.cookies.get(sess.cookie_name(settings.insecure_cookies))
    if cookie:
        sess.clear_session(db, cookie)
        db.commit()
    resp = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
    sess.clear_cookie(resp, settings.insecure_cookies)
    return resp


@router.get("/me")
def me(request: Request, principal=Depends(get_principal), db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.subject == principal.subject))
    return {"subject": principal.subject, "email": user.email if user else None,
            "platform_admin": principal.platform_admin, "auth_via": getattr(request.state, "auth_via", None)}
