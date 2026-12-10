"""알림 채널 API(이슈 #323). **플랫폼 관리자만**.

- 웹훅 URL 은 요청 본문으로만 들어오고 응답·로그·감사 기록에는 나가지 않는다(마스킹된 앞부분과 지문만). 수정할 때는 새로 입력한다.
- 이 API 는 아무것도 직접 보내지 않는다. 테스트 전송도 outbox 에 넣고, 결과는 `.../deliveries` 로 확인한다.
- 모든 쓰기는 감사 기록(`notification.*`)에 남는다.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import notify
from ..db.models import NotificationChannel, NotificationDelivery
from . import audit
from .auth import Principal
from .deps import browser_guard, get_db, get_principal


class _NoEchoRoute(APIRoute):
    """FastAPI 의 기본 422 응답은 입력값(`input`)을 되돌려 준다. 웹훅 URL 이 실리지 않도록 항목 이름만 알린다."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def wrapped(request: Request):
            try:
                return await handler(request)
            except RequestValidationError as e:
                fields = sorted({str(x["loc"][1]) for x in e.errors() if len(x["loc"]) > 1 and x["loc"][1] in _FIELDS})
                raise HTTPException(422, "입력값이 올바르지 않다" + (f": {', '.join(fields)}" if fields else "")) from None
        return wrapped


_FIELDS = {"kind", "name", "url", "events", "enabled"}
router = APIRouter(prefix="/v1/notifications", tags=["notifications"], route_class=_NoEchoRoute)


class ChannelIn(BaseModel):
    kind: str = Field(max_length=30)
    name: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=1, max_length=notify.MAX_URL, repr=False)
    events: list[str] = Field(max_length=20)
    enabled: bool = True


class ChannelPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    url: str | None = Field(default=None, min_length=1, max_length=notify.MAX_URL, repr=False)
    events: list[str] | None = Field(default=None, max_length=20)
    enabled: bool | None = None


def _require_admin(principal: Principal) -> Principal:
    if not principal.platform_admin:
        raise HTTPException(403, "플랫폼 관리자만 사용할 수 있다")
    return principal


def admin_read(principal: Principal = Depends(get_principal)) -> Principal:
    return _require_admin(principal)


def admin_write(principal: Principal = Depends(browser_guard)) -> Principal:
    return _require_admin(principal)


def _get(db: Session, cid: str) -> NotificationChannel:
    try:
        ch = db.get(NotificationChannel, uuid.UUID(cid))
    except ValueError:
        ch = None
    if ch is None:
        raise HTTPException(404, "알림 채널을 찾을 수 없다")
    return ch


def _resolver(request: Request):
    return request.app.state.notify_net.get("resolver")     # 시험이 DNS 를 바꿔 끼운다


@router.get("/meta")
def meta(principal: Principal = Depends(admin_read)):
    return {"kinds": [{"kind": key, "label": k.label, "url_prefix": f"https://{k.hosts[0]}{k.path_prefix}"} for key, k in notify.KINDS.items()],
            "events": [{"event": key, "label": label} for key, label in notify.EVENTS.items()]}


@router.get("/channels")
def list_channels(principal: Principal = Depends(admin_read), db: Session = Depends(get_db)):
    return [notify.public(c) for c in db.scalars(select(NotificationChannel).order_by(NotificationChannel.name))]


@router.post("/channels", status_code=201)
def create_channel(body: ChannelIn, request: Request, principal: Principal = Depends(admin_write), db: Session = Depends(get_db)):
    try:
        ch = notify.create_channel(db, principal.subject, kind=body.kind, name=body.name, url=body.url, events=body.events,
                                   enabled=body.enabled, resolver=_resolver(request))
    except notify.NotifyError as e:
        db.rollback()
        raise HTTPException(422, str(e)) from None
    audit.record(db, principal.subject, "notification.channel.create", "notification_channel", ch.id, None,
                 {"name": ch.name, "kind": ch.kind, "events": ch.events, "enabled": ch.enabled, "url_fingerprint": ch.url_fingerprint})
    db.commit()
    return notify.public(ch)


@router.patch("/channels/{cid}")
def update_channel(cid: str, body: ChannelPatch, request: Request, principal: Principal = Depends(admin_write), db: Session = Depends(get_db)):
    ch = _get(db, cid)
    try:
        changed = notify.update_channel(db, ch, name=body.name, url=body.url, events=body.events, enabled=body.enabled,
                                        resolver=_resolver(request))
    except notify.NotifyError as e:
        db.rollback()
        raise HTTPException(422, str(e)) from None
    if changed:
        audit.record(db, principal.subject, "notification.channel.update", "notification_channel", ch.id, None,
                     {"name": ch.name, "changed": changed, "enabled": ch.enabled, "url_fingerprint": ch.url_fingerprint})
    db.commit()
    return notify.public(ch)


@router.delete("/channels/{cid}")
def delete_channel(cid: str, principal: Principal = Depends(admin_write), db: Session = Depends(get_db)):
    ch = _get(db, cid)
    name, target = ch.name, ch.id
    notify.delete_channel(db, ch)
    audit.record(db, principal.subject, "notification.channel.delete", "notification_channel", target, None, {"name": name})
    db.commit()
    return {"deleted": True}


@router.post("/channels/{cid}/test", status_code=202)
def test_channel(cid: str, request: Request, principal: Principal = Depends(admin_write), db: Session = Depends(get_db)):
    ch = _get(db, cid)
    row = notify.queue_test(db, ch)
    audit.record(db, principal.subject, "notification.channel.test", "notification_channel", ch.id, None, {"name": ch.name, "delivery": str(row.id)})
    db.commit()
    out = notify.delivery_public(row)
    request.app.state.notifier.wake()
    return out


@router.get("/channels/{cid}/deliveries")
def list_deliveries(cid: str, limit: int = 20, principal: Principal = Depends(admin_read), db: Session = Depends(get_db)):
    ch = _get(db, cid)
    q = (select(NotificationDelivery).where(NotificationDelivery.channel_id == ch.id)
         .order_by(NotificationDelivery.created_at.desc()).limit(max(1, min(limit, 100))))
    return [notify.delivery_public(r) for r in db.scalars(q)]
