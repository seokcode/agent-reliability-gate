"""프레임워크·라이브러리 연결부(기록 모드, D-28): 이미 쓰는 스택이 부르는 모델 호출을 ARG 기록(`arg.sdk` 의 Sink)에 남긴다.

- `record_call`: 프레임워크에 상관없이 쓰는 기본 함수. 어떤 프레임워크든 자기 콜백 안에서 이 함수를 부르면 된다(LangChain·LangGraph·Strands·AgentCore 전용 코드는
  **없다**: 각 프레임워크의 콜백 인터페이스를 공식 문서로 확인하지 않았기 때문이다. `docs/sdk.md` 참고).
- `litellm_success_callback`: LiteLLM 의 사용자 정의 성공 콜백. 시그니처 `(kwargs, completion_response, start_time, end_time)` 와 등록 방식
  `litellm.success_callback = [fn]`, `kwargs` 의 `model`·`messages`·`response_cost`·`litellm_params.metadata` 는 LiteLLM 공식 문서
  (docs.litellm.ai/docs/observability/custom_callback, 2026-11-18 확인)에 적힌 것이다. **문서에 적히지 않은 것**: `completion_response` 에서 응답 본문·토큰을 읽는 방법,
  `start_time`/`end_time` 의 타입. 그래서 그 부분은 값이 있을 때만 읽는 최선 노력 방식이고, 못 읽으면 필드를 비워 둔다(0 으로 채우지 않는다).

프롬프트 이름은 LiteLLM 호출의 `metadata={"arg_prompt": "ci_classify"}` 로 알려 준다. 기록 실패는 호출에 영향을 주지 않는다.
"""
from __future__ import annotations

from .client import _emit
from .sink import Sink


def record_call(*, model: str | None, input_text, output_text=None, prompt_name: str | None = None, prompt_digest: str | None = None,
                prompt_version: int | None = None, response_model: str | None = None, latency_ms: float | None = None,
                prompt_tokens: int | None = None, completion_tokens: int | None = None, cost: float | None = None,
                cost_estimated: bool = False, status: str = "ok", error: str | None = None, source: str = "manual",
                tags: list[str] | None = None, sink: Sink | None = None) -> None:
    """호출 한 건을 기록한다(예외를 던지지 않는다). 모르는 값은 None 으로 두면 기록에도 비어 있다."""
    rec = {"kind": "integration", "source": source, "prompt": {"name": prompt_name, "version": prompt_version, "digest": prompt_digest},
           "model_requested": model, "model_response": response_model, "status": status, "tags": list(tags or []),
           "latency_ms": latency_ms, "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens, "cost": cost,
           "cost_estimated": cost_estimated}
    if error:
        rec["error"] = error[:200]
    _emit(rec, input_text, output_text, sink)


def _first(*vals):
    for v in vals:
        if v is not None:
            return v
    return None


def _get(obj, name):
    """dict 또는 속성 접근. 없으면 None."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def _response_text(resp) -> str | None:
    """OpenAI 형식 응답(choices[0].message.content)이면 읽는다. 문서에 없는 구조라 실패하면 None."""
    try:
        choices = _get(resp, "choices")
        if choices:
            msg = _get(choices[0], "message")
            c = _get(msg, "content")
            return c if isinstance(c, str) else None
    except Exception:
        return None
    return None


def _usage(resp) -> tuple[int | None, int | None]:
    try:
        u = _get(resp, "usage")
        pt, ct = _get(u, "prompt_tokens"), _get(u, "completion_tokens")
        return (pt if isinstance(pt, int) else None), (ct if isinstance(ct, int) else None)
    except Exception:
        return None, None


def _latency_ms(start_time, end_time) -> float | None:
    try:
        return float((end_time - start_time).total_seconds() * 1000.0)
    except Exception:
        return None


def litellm_success_callback(kwargs, completion_response, start_time, end_time, sink: Sink | None = None) -> None:
    """`litellm.success_callback = [arg.sdk.integrations.litellm_success_callback]` 로 등록한다."""
    try:
        kw = kwargs or {}
        meta = (kw.get("litellm_params") or {}).get("metadata") or {}
        pt, ct = _usage(completion_response)
        cost = kw.get("response_cost")
        record_call(model=kw.get("model"), input_text=kw.get("messages"), output_text=_response_text(completion_response),
                    prompt_name=meta.get("arg_prompt"), response_model=_first(_get(completion_response, "model")),
                    latency_ms=_latency_ms(start_time, end_time), prompt_tokens=pt, completion_tokens=ct,
                    cost=cost if isinstance(cost, (int, float)) else None, source="litellm", sink=sink)
    except Exception:       # 콜백은 호출을 깨뜨리면 안 된다
        return
