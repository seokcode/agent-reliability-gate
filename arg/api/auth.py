"""인증과 프로젝트별 역할 검사.

- 인증: `Authorization: Bearer <token>`. 서버 쪽 토큰 목록(ARG_API_TOKENS_FILE)에는 토큰 자체가 아니라 sha256 해시만 둔다.
  로컬 개발용 ARG_DEV_TOKEN 은 ARG_ALLOW_DEV_TOKEN=1 일 때만 받는다. 운영 OIDC 는 AuthBackend 구현만 바꾸면 된다(인터페이스).
- 인가: 프로젝트마다 members 테이블의 역할(viewer < evaluator < approver < admin). 플랫폼 관리자(platform_admin)는 모든 프로젝트의 admin.
브라우저에 upstream 키를 내려보내지 않는다. 이 모듈은 upstream 키를 읽지 않는다.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import pathlib
from dataclasses import dataclass
from typing import Protocol

from ..db.models import Role

ROLE_ORDER = {Role.viewer: 0, Role.evaluator: 1, Role.approver: 2, Role.admin: 3}


@dataclass(frozen=True)
class Principal:
    subject: str
    platform_admin: bool = False


class AuthBackend(Protocol):
    def authenticate(self, token: str) -> Principal | None: ...


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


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
