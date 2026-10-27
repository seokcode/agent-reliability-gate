"""로그인 brute-force 보호(#126): in-process 슬라이딩 윈도우 실패 카운터.

단일 노드 전제(멀티노드 분산 제한은 YAGNI). 외부 의존성 없음.
- 키는 (ip, email_normalized). 실패만 센다. 성공하면 키를 리셋한다.
- 한도 초과면 429 + Retry-After. scrypt 검증 '전에' 차단해 CPU 부하도 막는다.
- 사용자 열거 방지: 키 존재 여부와 무관하게 동일하게 동작한다(이메일 존재를 응답으로 구분 불가).
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class LoginRateLimiter:
    """(ip, email) 별 실패 시도를 슬라이딩 윈도우로 센다. max_failures<=0 이면 비활성."""

    def __init__(self, max_failures: int, window_seconds: int) -> None:
        self._max = max_failures
        self._window = window_seconds
        self._fails: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self._max > 0

    def _prune(self, dq: "deque[float]", now: float) -> None:
        cutoff = now - self._window
        while dq and dq[0] <= cutoff:
            dq.popleft()

    def retry_after(self, ip: str, email: str, now: float | None = None) -> int:
        """한도를 이미 넘었으면 남은 차단 시간(초, >=1)을 돌려주고, 아니면 0."""
        if not self.enabled:
            return 0
        now = time.monotonic() if now is None else now
        key = (ip, email)
        with self._lock:
            dq = self._fails[key]
            self._prune(dq, now)
            if len(dq) < self._max:
                return 0
            # 가장 오래된 실패가 윈도우를 벗어나면 다시 시도 가능해진다.
            return max(1, int(dq[0] + self._window - now) + 1)

    def record_failure(self, ip: str, email: str, now: float | None = None) -> None:
        if not self.enabled:
            return
        now = time.monotonic() if now is None else now
        key = (ip, email)
        with self._lock:
            dq = self._fails[key]
            self._prune(dq, now)
            dq.append(now)

    def reset(self, ip: str, email: str) -> None:
        """성공 로그인 시 해당 키의 실패 누적을 지운다."""
        if not self.enabled:
            return
        with self._lock:
            self._fails.pop((ip, email), None)
