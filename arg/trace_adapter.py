"""에이전트 실행 기록에서 ARG 입력의 `tool_calls: [{name, arguments?}]` 를 뽑는다(P2). 순수 함수, 네트워크 없음.

지원 형식(공개된 직렬화 모양만, 이름은 프레임워크가 아니라 모양을 가리킨다):
- langchain-messages: 메시지 목록. AI 메시지의 `tool_calls: [{name, args}]` (LangChain·LangGraph 의 메시지 직렬화, `type: ai` 또는 `role: assistant`)
- openai-chat: Chat Completions 의 메시지 목록 또는 `choices[].message`. `tool_calls: [{function: {name, arguments}}]`
- openai-responses: Responses API 의 `output` 항목 목록. `type: function_call` 항목의 `name`, `arguments` (OpenAI Agents SDK 의 raw_item 도 같은 모양)
알 수 없는 모양은 조용히 빈 목록으로 두지 않고 오류로 거절한다. 인자(arguments)는 기본으로 버린다(`keep_args=True` 일 때만 남김).
이 저장소는 각 SDK 의 모든 버전을 검증하지 않았다. 변환 결과가 맞는지 팀이 실제 기록 한두 건으로 확인한다.
"""
from __future__ import annotations

import json

FORMATS = ("langchain-messages", "openai-chat", "openai-responses")


class TraceError(ValueError):
    pass


def _as_list(data, keys) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in keys:
            if isinstance(data.get(k), list):
                return data[k]
    raise TraceError(f"기록은 목록이거나 {list(keys)} 중 하나를 목록으로 가진 객체여야 한다")


def _call(name, args, keep_args: bool) -> dict:
    if not isinstance(name, str) or not name:
        raise TraceError("도구 호출에 이름이 없다")
    out = {"name": name}
    if keep_args and args is not None:
        out["arguments"] = args
    return out


def extract(data, fmt: str, keep_args: bool = False) -> list[dict]:
    """호출 순서대로 [{name, arguments?}]. 도구 호출이 하나도 없는 기록은 빈 목록(= 호출 없음)이다."""
    if fmt not in FORMATS:
        raise TraceError(f"지원 형식: {FORMATS}")
    calls: list[dict] = []
    if fmt == "langchain-messages":
        for m in _as_list(data, ("messages",)):
            if not isinstance(m, dict):
                raise TraceError("메시지는 객체여야 한다")
            if m.get("type") in ("ai", "AIMessage", "AIMessageChunk") or m.get("role") == "assistant":
                for c in m.get("tool_calls") or []:
                    calls.append(_call(c.get("name"), c.get("args"), keep_args))
    elif fmt == "openai-chat":
        items = data
        if isinstance(data, dict) and isinstance(data.get("choices"), list):
            items = [c.get("message") for c in data["choices"] if isinstance(c, dict)]
        for m in _as_list(items, ("messages",)):
            if not isinstance(m, dict):
                raise TraceError("메시지는 객체여야 한다")
            for c in m.get("tool_calls") or []:
                fn = c.get("function") or {}
                args = fn.get("arguments")
                if keep_args and isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        pass
                calls.append(_call(fn.get("name"), args, keep_args))
    else:
        for it in _as_list(data, ("output", "new_items", "items")):
            if isinstance(it, dict) and isinstance(it.get("raw_item"), dict):
                it = it["raw_item"]
            if isinstance(it, dict) and it.get("type") == "function_call":
                args = it.get("arguments")
                if keep_args and isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        pass
                calls.append(_call(it.get("name"), args, keep_args))
    return calls
