"""`unspecified_failure` 후보 탐지기(결정적 규칙, 모델 호출 없음).

`unspecified_failure` 는 "실패했다는 사실(종료 코드·task 실패)만 로그에 보이고 그 앞에 실제 원인 줄이 없다"는 뜻의 라벨이다.
예: `##[error]Process completed with exit code 1.` 앞에 환경 변수 블록과 `Run ...` 줄만 있는 경우, npm 이 도움말만 찍고 종료한 경우,
Gradle `Execution failed for task` 뒤에 원인 설명이 없는 경우.

구분:
- 래퍼 줄 앞에 원인 줄(`npm ERR! code ERESOLVE`, 컴파일 오류, 테스트 실패 출력, 403 등)이 있으면 그 원인으로 라벨한다 → 여기서는 후보가 아니다.
- 원인은 보이나 분류에 없으면 `other` 다(예: 서식 검사가 의도적으로 실패, 취소됨, 외부 도구가 보고한 findings).

이 모듈은 '후보'를 고르는 규칙이다. 최종 라벨은 사람 또는 모델 합의로 확정한다(규칙은 보수적이라 놓치는 것은 있어도
원인 줄이 있는 로그를 후보로 올리지 않는 쪽으로 만들었다)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

LABEL = "unspecified_failure"

# 실패했다는 사실만 알려 주는 래퍼 줄
_WRAPPER = [re.compile(p, re.I) for p in (
    # 줄 전체가 '실패했다'는 사실만 말하는 형태여야 한다(앞에 설명이 붙은 줄은 원인일 수 있으므로 래퍼가 아니다).
    r"^(error:? )?process completed with exit code \d+\.?\s*$",
    r"^(error:? )?the process '.*' failed with exit code \d+\.?\s*$",
    r"^(error:? )?(command )?exit(ed)? (with )?(status|code)[: ]+\d+\.?\s*$",
    r"^\s*exit code:? \d+\s*$",
    r"^(error:? )?script \".*\" exited with code \d+\s*$",
    r"^error:? script \".*\" exited with code \d+\s*$",
    r"^(error )?command failed with exit code \d+\.?\s*$",
    r"^\s*make(\[\d+\])?: \*\*\* .*error \d+\s*$",
    r"^execution failed for task.*$",
    r"^\s*> task .* failed\s*$",
    r"^failure: build failed with an exception\.?\s*$",
    r"^\* what went wrong:\s*$",
    r"^\s*build failed.*$",
    r"^\s*task failed.*$",
    r"^\s*(info )?visit https://yarnpkg\.com/en/docs/cli/.*$",
    r"^\s*yarn run v\d.*$",
    r"^code elifecycle\s*$",
    r"^errno \d+\s*$",
)]

# 원인으로 읽힐 수 있는 신호 단어. 래퍼·잡음이 아닌 줄에 이것이 하나라도 있으면 '원인 줄이 있다'로 본다.
_SIGNAL = re.compile(
    r"error|fail|denied|forbidden|unauthori[sz]ed|not found|no such|cannot|can't|couldn't|could not|unable|timeout|timed out|"
    r"refused|reset|unreachable|invalid|missing|undefined|exception|panic|fatal|killed|oom|conflict|unsupported|expired|"
    r"assert|expected|✕|✖|\bFAIL\b|\b(40[0-9]|50[0-9]|429)\b|not allowed|not permitted|cancel|deprecated|abort|"
    r"traceback|segfault|core dumped|\bERR!?\b|(?-i:\bE[A-Z]{4,}\b)|redeclared|out of sync|mismatch|differ|incompatible|requires|regenerate|"
    r"^\s+at \S|^\s*[\w./-]+:\d+(:\d+)?: ",
    re.I,
)

# 잡음: 환경·단계 표시·경고. 원인 신호 검사에서 제외한다.
_NOISE = [re.compile(p) for p in (
    r"^\s*$", r"^\s*##\[(group|endgroup|warning|notice|debug)\]", r"^\s*Run \S", r"^\s*shell: ", r"^\s*(env|with):\s*$",
    r"^\s*\d{4}-\d{2}-\d{2}T[\d:.]+Z? *$",
    r"^\s*…\(.*생략.*\)…\s*$", r"^\s*\.\.\.\(.*\)\.\.\.\s*$",
)]

_NPM_PREFIX = re.compile(r"^\s*npm (?:ERR!|error)\s?", re.I)
_ADDING_NOISE_WORDS = re.compile(r"^(Waiting for|Cleaning up|Post job|Evaluate and set|Complete job|Cleaning up orphan)", re.I)


@dataclass
class Verdict:
    wrapper_only: bool
    wrapper_lines: list[str] = field(default_factory=list)
    signal_lines: list[str] = field(default_factory=list)   # 원인 줄로 보이는 줄(있으면 후보 아님)
    reason: str = ""


def _is_wrapper(line: str) -> bool:
    return any(p.search(line) for p in _WRAPPER)


def _is_noise(line: str) -> bool:
    return any(p.search(line) for p in _NOISE) or bool(_ADDING_NOISE_WORDS.search(line.strip()))


def classify(log: str) -> Verdict:
    """로그가 '래퍼 줄만 있고 원인 줄은 없는지' 판정한다."""
    wrappers: list[str] = []
    signals: list[str] = []
    in_block = False   # env:/with: 블록 안의 들여쓴 줄은 설정값이므로 원인 신호로 보지 않는다
    for raw in (log or "").splitlines():
        if re.match(r"^\s*(env|with):\s*$", raw):
            in_block = True
            continue
        if in_block:
            if raw.startswith("  ") or not raw.strip():
                continue
            in_block = False
        line = _NPM_PREFIX.sub("", raw)
        if _is_noise(raw) or _is_noise(line):
            continue
        # ##[error] 접두는 벗기고 본문으로 판단한다(래퍼면 래퍼, 아니면 원인 신호 검사).
        body = re.sub(r"^\s*##\[error\]\s*", "", line)
        if _is_wrapper(body):
            wrappers.append(raw.strip()[:160])
            continue
        if re.match(r"^\s*##\[error\]", line) or _SIGNAL.search(body):   # 래퍼가 아닌 ##[error] 줄은 그 자체가 원인 줄이다
            signals.append(raw.strip()[:160])
    if not wrappers:
        return Verdict(False, wrappers, signals, "래퍼 줄(종료 코드·task 실패)이 없다")
    if signals:
        return Verdict(False, wrappers, signals, "래퍼 앞뒤에 원인으로 읽히는 줄이 있다")
    return Verdict(True, wrappers, signals, "래퍼 줄만 있고 원인 줄이 없다")


_BOUNDARY = re.compile(r"^\s*(##\[endgroup\]|shell: .*)\s*$")


def last_step_output(log: str) -> list[str]:
    """마지막 단계 경계(`##[endgroup]`, `shell:`) 뒤에서, 잡음(env/with 블록·단계 표시·경고)과 래퍼 줄을 뺀 줄 = 실패한 단계가 실제로 출력한 내용.
    비어 있으면 그 단계는 아무것도 말하지 않고 종료 코드만 남긴 것이다(구조적으로 '원인 미지정')."""
    lines = (log or "").splitlines()
    cut = 0
    for i, raw in enumerate(lines):
        if _BOUNDARY.match(raw):
            cut = i + 1
    out: list[str] = []
    in_block = False
    for raw in lines[cut:]:
        if re.match(r"^\s*(env|with):\s*$", raw):
            in_block = True
            continue
        if in_block:
            if raw.startswith("  ") or not raw.strip():
                continue
            in_block = False
        line = _NPM_PREFIX.sub("", raw)
        if _is_noise(raw) or _is_noise(line):
            continue
        if _is_wrapper(re.sub(r"^\s*##\[error\]\s*", "", line)):
            continue
        out.append(raw.strip()[:160])
    return out


def classify_strict(log: str) -> Verdict:
    """엄격판: `classify` 가 래퍼 전용이라고 보고, 게다가 실패한 단계의 출력이 **하나도 없을 때만** 래퍼 전용이다.
    `classify` 는 원인 '키워드'가 없으면 후보로 올려서(예: `37 vulnerabilities found`, `Pattern ... does not match any files`) 놓치는 원인 줄이 있다.
    엄격판은 키워드가 아니라 구조(단계 출력 없음)로 판단하므로 자동 확정(T1)에는 이쪽만 쓴다."""
    v = classify(log)
    if not v.wrapper_only:
        return v
    shown = last_step_output(log)
    if shown:
        return Verdict(False, v.wrapper_lines, shown[:5], "실패한 단계가 출력한 줄이 있다(원인일 수 있음)")
    return Verdict(True, v.wrapper_lines, [], "래퍼 줄만 있고 실패한 단계의 출력이 없다")


def is_unspecified_candidate(log: str) -> bool:
    return classify(log).wrapper_only


def is_unspecified_strict(log: str) -> bool:
    return classify_strict(log).wrapper_only
