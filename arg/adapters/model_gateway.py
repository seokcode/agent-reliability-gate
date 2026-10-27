"""모델 게이트웨이 경계(OpenAI 호환 HTTP). 게이트웨이 URL(ARG_GATEWAY_URL, 예전 이름 LITELLM_BASE_URL 도 읽음)은 선택 설정이다."""
from __future__ import annotations

import urllib.request
from typing import Protocol

from .. import common as _c


class ModelGateway(Protocol):
    configured: bool

    def healthy(self) -> bool: ...
    def price_registered(self, model: str) -> bool: ...


class ProxyGateway:
    """HTTP 게이트웨이(프록시)를 쓰는 구현. 주소가 없으면 configured=False 이고 healthy()=False 다(핵심 흐름은 멈추지 않는다)."""

    def __init__(self, base_url: str | None = None):
        self.base_url = (base_url if base_url is not None else _c.cfg("ARG_GATEWAY_URL", "")).rstrip("/")
        self.configured = bool(self.base_url)

    def healthy(self) -> bool:
        if not self.configured:
            return False
        try:
            with urllib.request.urlopen(self.base_url + "/health/liveliness", timeout=3) as r:
                return r.status == 200
        except Exception:
            return False

    def price_registered(self, model: str) -> bool:
        return bool(self.configured and _c.price_registered(model))


class NullModelGateway:
    configured = False

    def healthy(self) -> bool:
        return False

    def price_registered(self, model: str) -> bool:
        return False
