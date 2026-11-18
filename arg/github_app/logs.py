"""job 로그 정리: 비밀값 가리기, 타임스탬프 제거, 실패 구간 자르기.

로그는 **신뢰할 수 없는 입력**이다(로그 속 문장이 판정 모델에 지시처럼 읽힐 수 있다). 여기서는 비밀값을 가리고 길이를 줄이기만 하고,
지시문 저항은 기존 attack_resistance 지표 체계로 따로 본다. 저장·코멘트·모델 입력 전에 항상 `prepare` 를 거친다.
"""
from __future__ import annotations

import re

from .. import checklist

TS = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ", re.M)
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
EXTRA_SECRETS = [
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{5,}\b"),
    re.compile(r"(?i)\b(bearer|token|authorization)\b[\s:=]+[A-Za-z0-9._~+/=-]{12,}"),
    re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key)\b\s*[:=]\s*\S{4,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
]
MASK = "[MASKED]"
MAX_CHARS = 20000
MAX_LINES = 200


def mask(text: str) -> str:
    """먼저 여기 패턴(특히 여러 줄 비공개 키 블록)을 적용하고, 그 뒤에 기존 `checklist.mask` 를 적용한다.
    순서가 중요하다: 기존 마스커가 PEM 헤더를 먼저 바꾸면 블록 패턴이 맞지 않아 키 본문이 남는다(시험으로 확인한 결함)."""
    out = text
    for rx in EXTRA_SECRETS:
        out = rx.sub(MASK, out)
    return checklist.mask(out)


def clean(text: str) -> str:
    return ANSI.sub("", TS.sub("", text))


def failure_section(log: str, max_lines: int = MAX_LINES, max_chars: int = MAX_CHARS) -> str:
    """`##[error]` 줄이 있으면 첫 오류 60줄 전부터 마지막 오류 5줄 뒤까지, 없으면 끝 부분을 남긴다. 길이 상한은 글자 수로도 건다."""
    lines = log.splitlines()
    idx = [i for i, l in enumerate(lines) if "##[error]" in l]
    if idx:
        a, b = max(0, idx[0] - 60), min(len(lines), idx[-1] + 6)
        lines = lines[a:b]
    if len(lines) > max_lines:
        lines = lines[-max_lines:]
    text = "\n".join(lines)
    return text[-max_chars:] if len(text) > max_chars else text


def prepare(raw_log: str) -> str:
    """수집한 원문 로그 -> 저장·분류에 쓸 마스킹된 실패 구간. 마스킹을 먼저 하고 자른다(잘린 경계에서 비밀값이 새지 않게)."""
    return failure_section(mask(clean(raw_log)))
