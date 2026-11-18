"""`@arg.track`: 이미 LiteLLM·OpenAI SDK 를 쓰는 함수의 입력·출력을 기록한다. 호출 방식은 바꾸지 않는다(기록 모드).

함수의 반환값(문자열 또는 JSON 으로 만들 수 있는 값)을 출력으로 본다. 함수가 예외를 던지면 오류로 기록하고 그대로 다시 던진다.
기록 실패는 함수 동작에 영향을 주지 않는다.
"""
from __future__ import annotations

import functools
import json
import time

from .client import _emit
from .prompts import Prompt


def _as_text(v) -> str:
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)


def track(prompt: Prompt | str | None = None, model: str | None = None, answer_type: str | None = None, tags=None, sink=None):
    """prompt: `arg.prompt(...)` 로 만든 Prompt 또는 이름 문자열. model: 이 함수가 쓰는 모델 이름(알고 있으면 기록에 남는다)."""
    if isinstance(prompt, Prompt):
        meta = {"name": prompt.name, "version": prompt.version, "digest": prompt.digest}
    else:
        meta = {"name": prompt, "version": None, "digest": None}

    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            t0 = time.time()
            inp = {"args": list(args), "kwargs": kwargs}
            rec = {"kind": "track", "function": f"{fn.__module__}.{fn.__qualname__}", "prompt": meta, "model_requested": model,
                   "answer_type": answer_type, "tags": list(tags or [])}
            try:
                out = fn(*args, **kwargs)
            except Exception as e:
                rec.update(status="error", error=f"{type(e).__name__}: {str(e)[:200]}", latency_ms=(time.time() - t0) * 1000.0)
                _emit(rec, _as_text(inp), None, sink)
                raise
            rec.update(status="ok", latency_ms=(time.time() - t0) * 1000.0)
            _emit(rec, _as_text(inp), _as_text(out), sink)
            return out
        return wrapper
    return deco
