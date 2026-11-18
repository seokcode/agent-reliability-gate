"""웹훅 수신: 서명 검증(X-Hub-Signature-256, HMAC-SHA256), 헤더·본문 해석.

서명이 틀리거나 없으면 아무것도 하지 않고 거부한다(401). 비교는 상수 시간(`hmac.compare_digest`)으로 한다.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass


class WebhookError(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message
        super().__init__(f"{status}: {message}")


@dataclass(frozen=True)
class Delivery:
    delivery_id: str
    event: str
    payload: dict


def sign(secret: str | bytes, body: bytes) -> str:
    key = secret.encode("utf-8") if isinstance(secret, str) else secret
    return "sha256=" + hmac.new(key, body, hashlib.sha256).hexdigest()


def verify_signature(secret: str | bytes | None, body: bytes, header: str | None) -> bool:
    if not secret or not header or not header.startswith("sha256="):
        return False
    return hmac.compare_digest(sign(secret, body), header)


def parse(headers, body: bytes, secret: str | bytes | None) -> Delivery:
    """헤더 이름은 대소문자를 구분하지 않는다. 서명 검증을 가장 먼저 한다(통과 전에는 본문을 해석하지 않는다)."""
    h = {k.lower(): v for k, v in dict(headers).items()}
    if not secret:
        raise WebhookError(503, "웹훅 비밀값이 설정되지 않았다(ARG_GITHUB_WEBHOOK_SECRET)")
    if not verify_signature(secret, body, h.get("x-hub-signature-256")):
        raise WebhookError(401, "서명이 맞지 않는다")
    delivery_id, event = h.get("x-github-delivery"), h.get("x-github-event")
    if not delivery_id or not event:
        raise WebhookError(400, "X-GitHub-Delivery, X-GitHub-Event 헤더가 필요하다")
    try:
        payload = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise WebhookError(400, "본문이 JSON 이 아니다") from None
    if not isinstance(payload, dict):
        raise WebhookError(400, "본문이 JSON 객체가 아니다")
    return Delivery(delivery_id, event, payload)
