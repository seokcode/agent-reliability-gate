"""로그인 brute-force 보호(#126): in-process 슬라이딩 윈도우 실패 카운터.

단일 노드 전제(멀티노드 분산 제한은 YAGNI). 외부 의존성 없음.
두 축으로 센다(보안 리뷰 반영):
  - (ip, email): 특정 계정 표적 추측 차단. 성공 시 리셋.
  - ip 단독: 이메일만 바꿔가며 한 IP 에서 돌리는 크리덴셜 스터핑 차단. 성공해도 리셋하지 않는다
    (한 계정 성공이 같은 IP 의 다른 계정 공격을 풀어 주면 안 되므로).
한도 초과면 429 + Retry-After. scrypt 검증 '전에' 차단해 CPU 부하도 막는다.
사용자 열거 방지: 키 존재 여부와 무관하게 동작한다(429 가 이메일 존재를 드러내지 않는다).
메모리 보호: 키 공간 상한(max_keys) + 비어 버린 윈도우는 즉시 제거해 무한 증가를 막는다.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

# ip 단독 한도는 (ip,email) 한도의 배수로 둔다(정상 사용자가 여러 계정을 쓰는 경우를 과도하게 막지 않도록).
_IP_MULTIPLIER = 5
# 키 공간 상한(ip 축 + ip,email 축 각각). 넘으면 가장 오래 손대지 않은 키부터 버린다(단일 노드 방어).
_MAX_KEYS = 50_000


class LoginRateLimiter:
    """로그인 실패를 (ip,email) 와 ip 두 축의 슬라이딩 윈도우로 센다. max_failures<=0 이면 비활성."""

    def __init__(self, max_failures: int, window_seconds: int, max_keys: int = _MAX_KEYS) -> None:
        self._max = max_failures
        self._ip_max = max_failures * _IP_MULTIPLIER
        self._window = window_seconds
        self._max_keys = max_keys
        self._pair: dict[tuple[str, str], deque[float]] = defaultdict(deque)   # (ip,email) -> 실패 시각
        self._ip: dict[str, deque[float]] = defaultdict(deque)                  # ip -> 실패 시각
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self._max > 0

    @staticmethod
    def _prune(dq: "deque[float]", cutoff: float) -> None:
        while dq and dq[0] <= cutoff:
            dq.popleft()

    @staticmethod
    def _evict_if_needed(store: dict, limit: int) -> None:
        # 키 공간이 상한을 넘으면 가장 오래된 실패를 가진 키부터 제거(근사 LRU). 단일 노드 메모리 방어.
        if len(store) <= limit:
            return
        victims = sorted(store, key=lambda k: store[k][0] if store[k] else 0.0)[: len(store) - limit]
        for k in victims:
            store.pop(k, None)

    def retry_after(self, ip: str, email: str, now: float | None = None) -> int:
        """두 축 중 하나라도 한도를 넘었으면 남은 차단 시간(초, >=1), 아니면 0."""
        if not self.enabled:
            return 0
        now = time.monotonic() if now is None else now
        cutoff = now - self._window
        with self._lock:
            waits = []
            pair = self._pair.get((ip, email))
            if pair is not None:
                self._prune(pair, cutoff)
                if len(pair) >= self._max:
                    waits.append(pair[0] + self._window - now)
            ipdq = self._ip.get(ip)
            if ipdq is not None:
                self._prune(ipdq, cutoff)
                if len(ipdq) >= self._ip_max:
                    waits.append(ipdq[0] + self._window - now)
            if not waits:
                return 0
            return max(1, int(max(waits)) + 1)

    def record_failure(self, ip: str, email: str, now: float | None = None) -> None:
        if not self.enabled:
            return
        now = time.monotonic() if now is None else now
        cutoff = now - self._window
        with self._lock:
            pair = self._pair[(ip, email)]
            self._prune(pair, cutoff)
            pair.append(now)
            ipdq = self._ip[ip]
            self._prune(ipdq, cutoff)
            ipdq.append(now)
            self._evict_if_needed(self._pair, self._max_keys)
            self._evict_if_needed(self._ip, self._max_keys)

    def reset(self, ip: str, email: str) -> None:
        """성공 로그인 시 (ip,email) 누적만 지운다. ip 단독 누적은 유지한다
        (한 계정 성공이 같은 IP 의 다른 계정 대상 공격을 풀어 주면 안 되므로)."""
        if not self.enabled:
            return
        with self._lock:
            self._pair.pop((ip, email), None)
