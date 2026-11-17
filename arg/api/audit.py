"""감사 로그. 모든 쓰기 요청은 actor·action·target 을 남긴다. detail 에는 프롬프트·응답 본문이나 비밀값을 넣지 않는다."""
from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from ..db.models import AuditLog

FORBIDDEN_DETAIL_KEYS = {"prompt", "response", "output", "text", "token", "password", "secret", "api_key"}


def _clean(detail: dict | None) -> dict | None:
    if not detail:
        return None
    return {k: v for k, v in detail.items() if k.lower() not in FORBIDDEN_DETAIL_KEYS}


def record(db: Session, actor: str, action: str, target_type: str, target_id=None, project_id: uuid.UUID | None = None,
           detail: dict | None = None) -> None:
    detail = _clean(detail)
    via = db.info.get("audit_via")      # set by project_access when the effective role is derived from org/team membership
    if via:
        detail = {**(detail or {}), "via": via}
    db.add(AuditLog(actor=actor, action=action, target_type=target_type,
                    target_id=str(target_id) if target_id is not None else None, project_id=project_id, detail=detail))
