"""trace store 중립성·장애 격리 회귀 테스트 (#25).

관측 백엔드(Langfuse 등)가 미설정이거나 다운이어도 핵심 흐름이 깨지지 않아야 한다:
- 환경변수가 없으면 NullTraceStore 가 선택된다.
- NullTraceStore 는 trace/score 를 조용히 생략하고 예외를 던지지 않는다(gate 로 전파 금지).
- 활성 구현도 백엔드 호출 실패를 삼켜 False 를 돌려준다(상위 흐름 비차단).
"""
from __future__ import annotations

import pytest

from arg.adapters.trace_store import (
    RemoteTraceStore,
    NullTraceStore,
    from_env,
)


def test_from_env_without_config_selects_null(monkeypatch):
    """host/key 환경변수가 없으면 Null 구현이 쓰인다(기본 안전)."""
    for var in ("ARG_TRACE_HOST", "ARG_TRACE_PUBLIC_KEY", "ARG_TRACE_SECRET_KEY"):
        monkeypatch.delenv(var, raising=False)
    store = from_env()
    assert isinstance(store, NullTraceStore)
    assert store.configured is False


@pytest.mark.parametrize("missing", ["ARG_TRACE_HOST", "ARG_TRACE_PUBLIC_KEY", "ARG_TRACE_SECRET_KEY"])
def test_from_env_partial_config_selects_null(monkeypatch, missing):
    """일부 키만 있어도(부분 설정) 활성화하지 않는다 — 잘못된 활성화로 인한 런타임 실패 방지."""
    monkeypatch.setenv("ARG_TRACE_HOST", "http://localhost:3000")
    monkeypatch.setenv("ARG_TRACE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("ARG_TRACE_SECRET_KEY", "sk-test")
    monkeypatch.delenv(missing, raising=False)
    assert isinstance(from_env(), NullTraceStore)


def test_null_store_is_silent_noop():
    """Null 구현은 예외 없이 no-op — gate 흐름으로 장애가 전파되면 안 된다."""
    store = NullTraceStore()
    assert store.trace_url("any-trace") is None
    assert store.push_score("t", "correctness", 1.0) is False
    # 반복 호출도 안전
    assert store.push_score("t", "safety", 0.0, comment="x", score_id="s1") is False


def test_active_store_swallows_backend_failure(monkeypatch):
    """활성 구현도 백엔드 호출 실패를 삼켜 False 를 돌려준다(관측 다운이 gate 실패로 전파 금지)."""
    store = RemoteTraceStore()

    def boom(*a, **k):
        raise RuntimeError("backend down")

    # langfuse 모듈 호출 지점을 실패시킨다(점(point)에서 패치).
    import arg.langfuse as lf

    monkeypatch.setattr(lf, "post_score", boom)
    monkeypatch.setattr(lf, "trace_url", boom)

    assert store.push_score("t", "correctness", 1.0) is False
    assert store.trace_url("t") is None
