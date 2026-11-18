"""`complete`: 모델 사전 검증(8-1) -> 사용자 게이트웨이로 직접 호출(`arg.common.call_llm`) -> 기록. D-28: ARG 는 호출을 대신 중계하지 않고 키를 보관하지 않는다.

사전 검증 처리(`preflight`): `warn`(기본) = 멈춤 판정이어도 경고만 기록하고 호출은 계속(운영 호출을 ARG 가 막지 않는다, D-23 임시 기본값),
`stop` = 멈춤 판정이면 `PreflightError` 를 던짐, `off` = 하지 않음. 검증 결과는 `arg.preflight` 의 재사용 시간 제한 안에서 재사용된다.
기록(Sink) 실패는 호출에 영향을 주지 않는다.
"""
from __future__ import annotations

import contextvars
import os
import time
from dataclasses import dataclass, field

from .. import common as ac
from .prompts import Prompt
from .sink import Sink, get_sink, set_sink

_CAPTURE: contextvars.ContextVar[list | None] = contextvars.ContextVar("arg_sdk_capture", default=None)
_CONFIG = {"preflight": "warn", "model": None}


def configure(record_dir=None, store_io: bool | None = None, preflight: str | None = None, model: str | None = None) -> None:
    """프로세스 기본값을 바꾼다. 환경 변수(`ARG_SDK_RECORD_DIR`, `ARG_SDK_STORE_IO`, `ARG_SDK_PREFLIGHT`, `ARG_SDK_MODEL`)가 기본이다."""
    if record_dir is not None or store_io is not None:
        set_sink(Sink(record_dir, store_io))
    if preflight is not None:
        if preflight not in ("warn", "stop", "off"):
            raise ValueError("preflight 는 warn|stop|off")
        _CONFIG["preflight"] = preflight
    if model is not None:
        _CONFIG["model"] = model


def _preflight_mode() -> str:
    return os.environ.get("ARG_SDK_PREFLIGHT") or _CONFIG["preflight"]


@dataclass
class Completion:
    text: str
    record: dict = field(default_factory=dict)
    usage: dict = field(default_factory=dict)


def capture_start() -> list:
    """진입점 실행기(`arg run --entry`)가 쓴다: 이 컨텍스트에서 일어난 호출 기록을 모은다."""
    lst: list = []
    _CAPTURE.set(lst)
    return lst


def capture_stop() -> None:
    _CAPTURE.set(None)


def _emit(rec: dict, input_text, output_text, sink: Sink | None) -> None:
    cap = _CAPTURE.get()
    if cap is not None:
        cap.append(rec)
    (sink or get_sink()).record(rec, input_text, output_text)


def _verify(model: str) -> dict | None:
    mode = _preflight_mode()
    if mode == "off":
        return None
    from .. import preflight
    if not preflight.enabled():
        return None
    r = preflight.verify_model("sdk", model)
    if r["status"] in preflight.STOP and mode == "stop":
        raise preflight.PreflightError({"stopped": [r], "results": [r], "ok": False, "warnings": []})
    return {"status": r["status"], "response_model": r.get("response_model"), "reason": r.get("reason"), "warning": r.get("warning")}


def complete(prompt: Prompt | str, variables: dict | None = None, model: str | None = None, *, max_tokens: int = 300,
             temperature: float = 0.0, answer_type: str | None = None, tags: list[str] | None = None, call=None,
             sink: Sink | None = None) -> Completion:
    model = model or os.environ.get("ARG_SDK_MODEL") or _CONFIG["model"]
    if not model:
        raise ValueError("model 을 주거나 ARG_SDK_MODEL 을 설정한다")
    if isinstance(prompt, Prompt):
        text, meta = prompt.render(variables), {"name": prompt.name, "version": prompt.version, "digest": prompt.digest}
    else:
        from .. import versions
        text, meta = str(prompt), {"name": None, "version": None, "digest": versions.prompt_digest(str(prompt))}
        if variables:
            text = text.format(**variables)
    pre = _verify(model)
    t0 = time.time()
    rec = {"kind": "complete", "prompt": meta, "model_requested": model, "answer_type": answer_type, "tags": list(tags or []),
           "preflight": pre}
    try:
        r = (call or ac.call_llm)(model, text, temperature=temperature, max_tokens=max_tokens)
    except Exception as e:
        rec.update(status="error", error=f"{type(e).__name__}: {str(e)[:200]}", latency_ms=(time.time() - t0) * 1000.0)
        _emit(rec, text, None, sink)
        raise
    rec.update(status="ok", model_response=r.get("response_model"), latency_ms=r.get("latency_ms", (time.time() - t0) * 1000.0),
               prompt_tokens=r.get("prompt_tokens"), completion_tokens=r.get("completion_tokens"),
               cost=r.get("cost_header") if r.get("cost_header") is not None else r.get("cost_estimate"),
               cost_estimated=r.get("cost_header") is None and r.get("cost_estimate") is not None,
               gateway_model_name=r.get("gateway_model_name"), finish_reason=r.get("finish_reason"))
    _emit(rec, text, r["text"], sink)
    return Completion(r["text"], rec, {"prompt_tokens": r.get("prompt_tokens"), "completion_tokens": r.get("completion_tokens"),
                                       "cost": rec["cost"], "latency_ms": rec["latency_ms"]})
