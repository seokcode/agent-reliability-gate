"""모델·제공사 설정 API(이슈 #324): 제공사 연결(암호화 키), 연결 테스트, 호출 가능 모델, 용도별 모델 지정. **플랫폼 관리자만**.

- 키는 요청 본문으로만 들어오고 응답·로그·감사 기록에는 나가지 않는다(설정 여부와 지문만).
- 모든 쓰기는 감사 기록(`llm.*`)에 남는다. 감사 detail 에는 바뀐 항목 이름만 있고 키 값은 없다.
- 제공사로 나가는 요청은 `arg/netguard.py`(https 전용, 사설·메타데이터 주소 차단, 리다이렉트 불가)를 거친다. 사설 게이트웨이를 쓰려면 운영자가 환경 변수
  `ARG_LLM_ALLOW_PRIVATE_HOSTS`(쉼표)에 호스트를 명시해야 한다.
- 교차 판정 용도(`cross_judge`)는 다음 실행부터 적용된다(재배포 없음): 실행 시작 때 이 지정을 읽는다.
"""
from __future__ import annotations

import os
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db.models import LlmProvider
from ..llm import kinds, service
from . import audit
from .auth import Principal
from .deps import browser_guard, get_db, get_principal

router = APIRouter(prefix="/v1/llm", tags=["llm"])


class ProviderIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: str
    api_key: str = Field(min_length=1, max_length=2000, repr=False)
    base_url: str | None = Field(default=None, max_length=500)
    enabled: bool = True
    allow_patterns: list[str] | None = None
    deny_patterns: list[str] | None = None


class ProviderPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    api_key: str | None = Field(default=None, min_length=1, max_length=2000, repr=False)
    base_url: str | None = Field(default=None, max_length=500)
    enabled: bool | None = None
    allow_patterns: list[str] | None = None
    deny_patterns: list[str] | None = None


class RoleIn(BaseModel):
    model_id: str = Field(min_length=1, max_length=200)


def _admin(principal: Principal) -> Principal:
    if not principal.platform_admin:
        raise HTTPException(403, "플랫폼 관리자만 사용할 수 있다")
    return principal


def _net(request: Request) -> dict:
    """연결 테스트의 네트워크 설정. 시험은 app.state.llm_net 으로 resolver·opener 를 바꿔 끼운다."""
    cfg = dict(getattr(request.app.state, "llm_net", {}) or {})
    cfg.setdefault("allow_private", tuple(h.strip() for h in os.environ.get("ARG_LLM_ALLOW_PRIVATE_HOSTS", "").split(",") if h.strip()))
    return cfg


def _get(db: Session, pid: str) -> LlmProvider:
    try:
        key = uuid.UUID(pid)
    except ValueError:
        raise HTTPException(404, "제공사를 찾을 수 없다") from None
    p = db.get(LlmProvider, key)
    if p is None:
        raise HTTPException(404, "제공사를 찾을 수 없다")
    return p


def _bad(e: service.LlmError) -> HTTPException:
    return HTTPException(422, str(e))


@router.get("/kinds")
def list_kinds(principal: Principal = Depends(get_principal)):
    _admin(principal)
    return [{"kind": k.key, "label": k.label, "default_base_url": k.default_base_url, "base_url_required": k.default_base_url is None}
            for k in kinds.KINDS.values()]


@router.get("/providers")
def list_providers(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    _admin(principal)
    from sqlalchemy import select
    return [service.public(p) for p in db.scalars(select(LlmProvider).order_by(LlmProvider.name))]


@router.post("/providers", status_code=201)
def create_provider(body: ProviderIn, request: Request, principal: Principal = Depends(browser_guard), db: Session = Depends(get_db)):
    _admin(principal)
    net = _net(request)
    try:
        p = service.create_provider(db, principal.subject, name=body.name, kind=body.kind, api_key=body.api_key, base_url=body.base_url,
                                    enabled=body.enabled, allow_patterns=body.allow_patterns, deny_patterns=body.deny_patterns,
                                    allow_private=net["allow_private"], resolver=net.get("resolver"))
    except service.LlmError as e:
        raise _bad(e) from None
    audit.record(db, principal.subject, "llm.provider.create", "llm_provider", p.id, None,
                 {"name": p.name, "kind": p.kind, "enabled": p.enabled, "key_fingerprint": p.key_fingerprint})
    db.commit()
    return service.public(p)


@router.patch("/providers/{pid}")
def update_provider(pid: str, body: ProviderPatch, request: Request, principal: Principal = Depends(browser_guard), db: Session = Depends(get_db)):
    _admin(principal)
    p = _get(db, pid)
    net = _net(request)
    try:
        res = service.update_provider(db, p, name=body.name, base_url=body.base_url, api_key=body.api_key, enabled=body.enabled,
                                      allow_patterns=body.allow_patterns, deny_patterns=body.deny_patterns,
                                      allow_private=net["allow_private"], resolver=net.get("resolver"))
    except service.LlmError as e:
        db.rollback()
        raise _bad(e) from None
    if res["changed"]:
        audit.record(db, principal.subject, "llm.provider.update", "llm_provider", p.id, None, {"name": p.name, "changed": res["changed"]})
    db.commit()
    return {**service.public(p), "changed": res["changed"]}


@router.delete("/providers/{pid}")
def delete_provider(pid: str, principal: Principal = Depends(browser_guard), db: Session = Depends(get_db)):
    _admin(principal)
    p = _get(db, pid)
    name = p.name
    cleared = service.delete_provider(db, p)
    audit.record(db, principal.subject, "llm.provider.delete", "llm_provider", pid, None, {"name": name, "cleared_roles": cleared})
    db.commit()
    return {"deleted": True, "cleared_roles": cleared}


@router.post("/providers/{pid}/test")
def test_provider(pid: str, request: Request, principal: Principal = Depends(browser_guard), db: Session = Depends(get_db)):
    _admin(principal)
    p = _get(db, pid)
    net = _net(request)
    res = service.test_provider(db, p, allow_private=net["allow_private"], resolver=net.get("resolver"), opener=net.get("opener"))
    audit.record(db, principal.subject, "llm.provider.test", "llm_provider", p.id, None,
                 {"name": p.name, "ok": res["ok"], "models": len(res["models"]), "error": res["error"]})
    db.commit()
    return res


@router.get("/models")
def list_models(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    _admin(principal)
    return service.all_models(db)


@router.get("/roles")
def get_roles(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    _admin(principal)
    return service.roles(db)


@router.put("/roles/{role}")
def put_role(role: str, body: RoleIn, principal: Principal = Depends(browser_guard), db: Session = Depends(get_db)):
    _admin(principal)
    try:
        res = service.set_role(db, principal.subject, role, body.model_id)
    except service.LlmError as e:
        db.rollback()
        raise _bad(e) from None
    audit.record(db, principal.subject, "llm.role.set", "llm_role", role, None, {"model_id": body.model_id, "provider": res["provider"]})
    db.commit()
    return res


@router.delete("/roles/{role}")
def delete_role(role: str, principal: Principal = Depends(browser_guard), db: Session = Depends(get_db)):
    _admin(principal)
    if role not in service.ROLES:
        raise HTTPException(404, "알 수 없는 용도다")
    cleared = service.clear_role(db, role)
    if cleared:
        audit.record(db, principal.subject, "llm.role.clear", "llm_role", role, None, None)
    db.commit()
    return {"cleared": cleared}
