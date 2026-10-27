"""trace(관측) 경계. 설정하지 않으면 NullTraceStore 가 쓰여 trace 전송만 생략된다(핵심 기능은 계속 동작).
(환경변수 이름은 Stage B 에서 중립화 예정 — #81.)"""
from __future__ import annotations

from typing import Protocol

from .. import langfuse as _lf


class TraceStore(Protocol):
    configured: bool

    def trace_url(self, trace_id: str) -> str | None: ...
    def push_score(self, trace_id: str, name: str, value: float, comment: str | None = None, score_id: str | None = None) -> bool: ...


class RemoteTraceStore:
    configured = True

    def trace_url(self, trace_id: str) -> str | None:
        try:
            return _lf.trace_url(trace_id)
        except Exception:
            return None

    def push_score(self, trace_id, name, value, comment=None, score_id=None) -> bool:
        try:
            _lf.post_score(trace_id, name, value, comment=comment, score_id=score_id)
            return True
        except Exception:
            return False


class NullTraceStore:
    configured = False

    def trace_url(self, trace_id: str) -> str | None:
        return None

    def push_score(self, trace_id, name, value, comment=None, score_id=None) -> bool:
        return False


def from_env() -> TraceStore:
    """관측 호스트와 키가 모두 설정되어 있으면 원격 trace 전송, 아니면 Null. 환경변수는 ARG_TRACE_*(예전 이름 LANGFUSE_* 도 읽음)."""
    from .. import common as c
    if c.cfg("ARG_TRACE_HOST") and c.cfg("ARG_TRACE_PUBLIC_KEY") and c.cfg("ARG_TRACE_SECRET_KEY"):
        return RemoteTraceStore()
    return NullTraceStore()
