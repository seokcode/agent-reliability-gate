"""모델 게이트웨이 경계. 기본은 OpenAI 호환 HTTP 게이트웨이 호출이고, 게이트웨이 URL 은 선택 설정이다.
(환경변수 이름은 Stage B 에서 중립화 예정 — #81.)"""
from __future__ import annotations

import threading
import time
import urllib.error
import urllib.request
from typing import Callable, Protocol

from .. import common as _c

# /readyz 는 준비 상태 probe(10초마다, 시간 제한 3초)라 매번 바깥을 부르면 안 된다: 게이트웨이가 느리면 API 가 unready 로 빠져 서비스가 멈춘다.
HEALTH_TTL_S = 30.0        # 확인 결과를 이만큼 재사용(성공·실패 모두)
HEALTH_TIMEOUT_S = 1.5     # probe 시간 제한(3초)보다 충분히 짧게


class ModelGateway(Protocol):
    configured: bool

    def healthy(self) -> bool: ...
    def price_registered(self, model: str) -> bool: ...   # cost is knowable: gateway price (measured) or price table (estimated)


class HttpModelGateway:
    """OpenAI 호환 HTTP 게이트웨이(프록시)를 쓰는 구현. 주소가 없으면 configured=False 이고 healthy()=False 다(핵심 흐름은 멈추지 않는다)."""

    def __init__(self, base_url: str | None = None, clock: Callable[[], float] = time.monotonic):
        self.base_url = (base_url if base_url is not None else _c.cfg("ARG_GATEWAY_URL", "")).rstrip("/")
        self.configured = bool(self.base_url)
        self._clock, self._lock = clock, threading.Lock()
        self._cached: tuple[float, bool] | None = None

    def healthy(self) -> bool:
        """게이트웨이 상태. 결과를 HEALTH_TTL_S 동안 캐시하고, 확인은 HEALTH_TIMEOUT_S 안에 끝낸다(준비 상태 probe 를 막지 않게)."""
        if not self.configured:
            return False
        with self._lock:
            now = self._clock()
            if self._cached and now - self._cached[0] < HEALTH_TTL_S:
                return self._cached[1]
            ok = self._probe()
            self._cached = (now, ok)
            return ok

    def _probe(self) -> bool:
        """LiteLLM 은 /health/liveliness. 그것이 없는 OpenAI 호환 게이트웨이(예: Upstage 직접, 404)는 /v1/models 가 응답하면
        도달 가능으로 본다(#45). API 파드는 모델 키를 갖지 않으므로 401 도 '응답함'이다. 5xx·연결 실패는 비정상."""
        try:
            with urllib.request.urlopen(self.base_url + "/health/liveliness", timeout=HEALTH_TIMEOUT_S) as r:
                if r.status == 200:
                    return True
        except urllib.error.HTTPError as e:
            if e.code != 404:
                return False
        except Exception:
            return False
        try:
            with urllib.request.urlopen(self.base_url + "/v1/models", timeout=HEALTH_TIMEOUT_S) as r:
                return r.status < 500
        except urllib.error.HTTPError as e:
            return e.code < 500
        except Exception:
            return False

    def price_registered(self, model: str) -> bool:
        """비용을 알 수 있나: 게이트웨이 가격 등록(측정) 또는 설정 단가(arg/prices.yaml, 추정 #45).
        Upstage 처럼 비용 헤더를 주지 않는 게이트웨이에서도 단가표에 있는 모델은 '미측정'이 아니다."""
        return bool(self.configured and _c.price_known(model))


class NullModelGateway:
    configured = False

    def healthy(self) -> bool:
        return False

    def price_registered(self, model: str) -> bool:
        return False
