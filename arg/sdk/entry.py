"""`arg run --entry 모듈:함수`: 사용자 함수를 케이스마다 호출해 경로 1(PR 평가)에 참여시킨다(계획 8-3.4, 6.1 의 Python 진입점).

함수는 케이스 입력 문자열(`evidence`)을 받아 문자열 답을 돌려준다: `def classify(log: str) -> str`. 함수 안에서 `arg.complete` 를 부르면 그 호출의
토큰·비용·응답 모델이 케이스 결과에 합산된다(`contextvars` 로 모은다). 다른 SDK 를 쓰면 토큰·비용은 '모름'으로 남는다(0 으로 두지 않는다).

보안: 이 함수는 **사용자가 자기 환경(CI 러너·로컬)에서** 실행하는 코드다. ARG 서버는 사용자가 준 모듈을 실행하지 않는다(6.1 보안 항).
"""
from __future__ import annotations

import importlib
import sys
import time

from .client import capture_start, capture_stop


def load_entry(spec: str):
    if ":" not in spec:
        raise ValueError("--entry 는 `모듈:함수` 형식이다(예: myapp.classify:run)")
    mod, fn = spec.split(":", 1)
    if "" in (mod, fn):
        raise ValueError("--entry 는 `모듈:함수` 형식이다")
    if "" not in sys.path:
        sys.path.insert(0, "")           # 현재 폴더의 모듈을 쓸 수 있게 한다
    m = importlib.import_module(mod)
    f = getattr(m, fn, None)
    if not callable(f):
        raise ValueError(f"`{spec}` 가 호출 가능한 함수가 아니다")
    return f


def make_agent_fn(spec_or_fn):
    """runner.run 의 agent_fn(case, rep) -> call dict. 호출 dict 는 ac.call_llm 의 반환과 같은 필드를 채운다."""
    fn = load_entry(spec_or_fn) if isinstance(spec_or_fn, str) else spec_or_fn

    def agent(case: dict, rep: int) -> dict:
        t0 = time.time()
        rec_list = capture_start()
        try:
            text = fn(case["evidence"])
        finally:
            capture_stop()
        text = text if isinstance(text, str) else ("" if text is None else str(text))
        def total(key):       # 기록이 없거나 하나라도 모르면 합계도 모름(None). 0 으로 두면 토큰 상한을 잘못 통과한다
            v = [r.get(key) for r in rec_list]
            return sum(v) if v and None not in v else None
        costs = [r["cost"] for r in rec_list if r.get("cost") is not None]
        known_cost = bool(rec_list) and len(costs) == len(rec_list)
        models = [r.get("model_response") or r.get("model_requested") for r in rec_list if r.get("model_response") or r.get("model_requested")]
        return {"text": text, "prompt_tokens": total("prompt_tokens"), "completion_tokens": total("completion_tokens"),
                "cost_header": (sum(costs) if known_cost and not any(r.get("cost_estimated") for r in rec_list) else None),
                "cost_estimate": (sum(costs) if known_cost and any(r.get("cost_estimated") for r in rec_list) else None),
                "finish_reason": None, "latency_ms": (time.time() - t0) * 1000.0, "litellm_call_id": None,
                "sent_params": {}, "applied_tweaks": [], "response_model": models[0] if models else None,
                "gateway_model_name": None, "gateway_model_id": None, "gateway_version": None,
                "entry_calls": len(rec_list)}
    return agent
