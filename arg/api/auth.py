"""인증과 프로젝트별 역할 검사.

- 인증: `Authorization: Bearer <token>`. 서버 쪽 토큰 목록(ARG_API_TOKENS_FILE)에는 토큰 자체가 아니라 sha256 해시만 둔다.
  로컬 개발용 ARG_DEV_TOKEN 은 ARG_ALLOW_DEV_TOKEN=1 일 때만 받는다. 운영 OIDC 는 AuthBackend 구현만 바꾸면 된다(인터페이스).
- 인가: 프로젝트마다 members 테이블의 역할(viewer < evaluator < approver < admin). 플랫폼 관리자(platform_admin)는 모든 프로젝트의 admin.
브라우저에 upstream 키를 내려보내지 않는다. 이 모듈은 upstream 키를 읽지 않는다.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
import pathlib
import secrets
from dataclasses import dataclass
from typing import Protocol

from ..db.models import Role

ROLE_ORDER = {Role.viewer: 0, Role.evaluator: 1, Role.approver: 2, Role.admin: 3}

# 키 발급 시 허용되는 scope 목록(opus 리뷰: 생성 시 허용목록으로 강제).
ALLOWED_KEY_SCOPES = ("project",)
TOKEN_PREFIX = "arg_"
_LAST_USED_THROTTLE = dt.timedelta(minutes=5)   # last_used_at 는 키마다 5분에 한 번만 갱신(write 증폭 방지)


@dataclass(frozen=True)
class Principal:
    subject: str
    platform_admin: bool = False
    via_db_key: bool = False
    api_key_id: str | None = None     # DB API 키로 인증했으면 그 키 id(#24, 실행별 키 귀속)


class AuthBackend(Protocol):
    def authenticate(self, token: str) -> Principal | None: ...


def _hash(token: str) -> str:
    """토큰 → 저장용 해시. ARG_TOKEN_PEPPER 가 있으면 HMAC-SHA256(pepper, token), 없으면 SHA256(token).

    고엔트로피 랜덤 토큰이라 salt 는 불필요하고(opus 리뷰), pepper 는 DB 덤프만으로 유효성 확인을 막는 선택적 방어다.
    같은 입력은 항상 같은 해시 → 인덱스 조회가 가능하다. pepper 값은 로그·응답에 쓰지 않는다."""
    pepper = os.environ.get("ARG_TOKEN_PEPPER")
    if pepper:
        return hmac.new(pepper.encode("utf-8"), token.encode("utf-8"), hashlib.sha256).hexdigest()
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_token() -> tuple[str, str, str]:
    """새 API 키를 만든다. 반환: (전체 토큰, 저장용 해시, 표시용 끝 4자).

    전체 토큰은 호출자가 사용자에게 1회만 보여주고 버려야 한다(ARG 는 해시만 저장). `arg_` 접두는 시크릿 스캐너용."""
    token = TOKEN_PREFIX + secrets.token_hex(16)   # 128비트
    return token, _hash(token), token[-4:]


class TokenFileBackend:
    """sha256(token) -> {subject, platform_admin} 표를 JSON 파일에서 읽는다. 파일은 읽을 때마다 다시 로드하지 않고 시작 시 한 번 읽는다."""

    def __init__(self, path: str | None, dev_token: str | None = None, allow_dev_token: bool = False):
        self._table: dict[str, dict] = {}
        if path:
            self._table = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
        self._dev = _hash(dev_token) if (allow_dev_token and dev_token) else None

    def authenticate(self, token: str) -> Principal | None:
        h = _hash(token)
        if self._dev and hmac.compare_digest(h, self._dev):
            return Principal("dev", True)
        entry = self._table.get(h)
        if not entry:
            return None
        return Principal(str(entry["subject"]), bool(entry.get("platform_admin", False)))


def has_role(actual: Role | None, needed: Role) -> bool:
    return actual is not None and ROLE_ORDER[actual] >= ROLE_ORDER[needed]


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class DbTokenBackend:
    """DB 의 `api_keys` 를 조회하는 백엔드(#60). 발급·만료·폐기·사용추적이 되는 키.

    - 조회는 revoked_at IS NULL AND (expires_at IS NULL OR expires_at > now) 단일 조건 → not found/revoked/expired 를
      구분해 흘리지 않는다(모두 None 반환 → 호출부에서 동일 401).
    - DB 오류 시 **fail-closed**(None): DB 키는 못 쓰지만 파일 토큰(Chain 앞단)은 계속 동작한다.
    - last_used_at 은 키마다 5분에 한 번만, best-effort 로 갱신한다(실패해도 인증은 통과).
    - DB 키는 절대 platform_admin 을 부여하지 않는다(승격은 파일/명시 scope).
    """

    def __init__(self, session_factory):
        self._sf = session_factory

    def authenticate(self, token: str) -> "Principal | None":
        from sqlalchemy import select      # 지연 import: auth 모듈이 DB 세션에 강결합되지 않도록
        from ..db.models import ApiKey

        h = _hash(token)
        try:
            with self._sf() as db:
                key = db.scalar(select(ApiKey).where(ApiKey.token_hash == h))
                now = _utcnow()
                if key is None or key.revoked_at is not None:
                    return None
                if key.expires_at is not None and _ensure_aware(key.expires_at) <= now:
                    return None
                self._touch(db, key, now)
                return Principal(key.subject, platform_admin=False, via_db_key=True, api_key_id=str(key.id))
        except Exception:
            return None     # fail-closed

    @staticmethod
    def _touch(db, key, now: dt.datetime) -> None:
        last = key.last_used_at
        if last is not None and (now - _ensure_aware(last)) < _LAST_USED_THROTTLE:
            return
        try:
            key.last_used_at = now
            db.commit()
        except Exception:
            db.rollback()   # best-effort: 사용추적 실패가 인증을 막지 않는다


def _ensure_aware(d: dt.datetime) -> dt.datetime:
    """SQLite 등에서 naive 로 돌아온 datetime 을 UTC aware 로 맞춘다(aware/naive 비교 오류·오판 방지)."""
    return d if d.tzinfo is not None else d.replace(tzinfo=dt.timezone.utc)


class ChainAuthBackend:
    """여러 백엔드를 순서대로 시도해 첫 번째 성공(None 이 아닌 Principal)을 쓴다.

    기본 조립은 [TokenFileBackend, DbTokenBackend] — 기존 파일 토큰을 먼저 보고, 없으면 DB 키를 본다.
    이로써 #60 이전의 파일 토큰 흐름이 그대로 유지된다."""

    def __init__(self, backends: list[AuthBackend]):
        self._backends = backends

    def authenticate(self, token: str) -> "Principal | None":
        for b in self._backends:
            p = b.authenticate(token)
            if p is not None:
                return p
        return None
