"""GitHub App 이 쓰는 모델 호출 함수(경계: API 계층은 arg.common 을 직접 import 하지 않고 이 모듈을 거친다)."""
from __future__ import annotations


def default_llm(max_tokens: int = 300):
    from .. import common as ac

    def llm(model: str, prompt: str) -> str:
        return ac.call_llm(model, prompt, temperature=0.0, max_tokens=max_tokens)["text"]
    return llm
