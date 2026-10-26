"""세션 로그인 보조(#83). 쿠키 이름·발급·조회·CSRF 를 한곳에 모은다.

보안 결정(opus 리뷰): 쿠키는 HttpOnly, 기본 Secure, SameSite=Lax, 이름 `__Host-arg_session`(Secure 일 때).
세션 토큰은 256비트 랜덤, DB 에는 _hash(해시)만 저장. 절대 만료만(슬라이딩 없음). 로그아웃=행 삭제.
"""
from __future__ import annotations

import datetime as dt
import secrets

from sqlalchemy import delete, select
from sqlalchemy.orm import Session as OrmSession

from ..db.models import Session as SessionRow
from ..db.models import User
from .auth import _hash

_COOKIE_SECURE = "__Host-arg_session"     # Secure 전용(접두사 규칙상 Secure+Path=/+Domain 없음 필요)
_COOKIE_INSECURE = "arg_session"          # localhost HTTP 개발용


def cookie_name(insecure: bool) -> str:
    return _COOKIE_INSECURE if insecure else _COOKIE_SECURE


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _aware(d: dt.datetime) -> dt.datetime:
    return d if d.tzinfo is not None else d.replace(tzinfo=dt.timezone.utc)


def issue_session(db: OrmSession, user: User, ttl_seconds: int) -> str:
    """새 세션을 발급한다. 세션 고정 방지를 위해 기존 세션을 먼저 지우고, 평문 토큰(쿠키용)을 반환한다."""
    db.execute(delete(SessionRow).where(SessionRow.user_id == user.id))
    token = secrets.token_urlsafe(32)      # >=256비트
    db.add(SessionRow(user_id=user.id, token_hash=_hash(token), expires_at=_now() + dt.timedelta(seconds=ttl_seconds)))
    return token


def resolve_session(db: OrmSession, token: str) -> User | None:
    """쿠키 토큰 → User. 만료/부재면 None(만료 행은 지운다). 호출부는 DB 예외를 fail-closed 로 처리."""
    row = db.scalar(select(SessionRow).where(SessionRow.token_hash == _hash(token)))
    if row is None:
        return None
    if _aware(row.expires_at) <= _now():
        db.delete(row)
        db.commit()
        return None
    return db.get(User, row.user_id)


def clear_session(db: OrmSession, token: str) -> None:
    db.execute(delete(SessionRow).where(SessionRow.token_hash == _hash(token)))


def set_cookie(response, token: str, insecure: bool, ttl_seconds: int) -> None:
    response.set_cookie(cookie_name(insecure), token, max_age=ttl_seconds, httponly=True,
                        secure=not insecure, samesite="lax", path="/")


def clear_cookie(response, insecure: bool) -> None:
    response.delete_cookie(cookie_name(insecure), path="/")
