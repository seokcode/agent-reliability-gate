"""Evidence 규칙 검사 — 에이전트가 댄 근거 인용이 입력 로그에 실제로 있는지(결정적, 비용 0).

왜 필요한가: Evidence 지표는 solar-pro4 판정(GEval)이 채점하는데 느리고(분당 요청 한도) 비싸고 흔들린다.
"인용한 줄이 로그에 진짜 있는가"는 규칙으로도 잴 수 있어서, 판정과 규칙을 비교해 판정이 꼭 필요한 순간과
두 점수의 가중치를 데이터로 정한다(scripts/calibrate_evidence.py, arg/evidence_weights.json).

출력 형식(프롬프트 규약): 1행 = 라벨, 2행 이후 = `Evidence:` + 로그에서 인용한 줄(따옴표 가능, 여러 개 가능).
점수: 인용 조각(8자 이상) 중 로그에 (공백·대소문자 무시하고) 들어 있는 비율. 인용을 못 찾으면 None(측정 불가).
한계: '로그에 있다'가 '원인을 뒷받침한다'는 뜻은 아니다(관련 없는 줄을 정확히 인용할 수 있다). 그 부분은 판정이 본다."""
from __future__ import annotations

import json
import pathlib
import re

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\[\d+(?:;\d+)*m")
MIN_LEN = 8


def _norm(s: str) -> str:
    s = ANSI.sub("", s)
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


def _json_answer_as_text(output: str) -> str:
    """Built-in classify-p1 answers with one JSON line {"label", "evidence", ...}. Rewrite it as "label\nEvidence: ..." so the
    quote rules below apply. Without this every classify-p1 run had evidence_rule = missing (#248). Other text is unchanged."""
    s = (output or "").strip()
    m = re.search(r"\{.*\}", s, re.S) if s.startswith(("{", "```")) else None
    if not m:
        return output
    try:
        j = json.loads(m.group(0))
    except ValueError:
        return output
    ev = j.get("evidence") if isinstance(j, dict) else None
    if not isinstance(ev, str) or not ev.strip():
        return output
    return f"{j.get('label', '')}\nEvidence: {ev}"


def quotes(output: str) -> list[str]:
    """2행 이후(Evidence: 뒤)에서 인용 조각을 뽑는다. 따옴표로 감싼 조각이 있으면 그것들, 없으면 줄 전체.
    JSON 한 줄 답({"label", "evidence"})은 같은 형식으로 바꿔 읽는다."""
    lines = [l for l in _json_answer_as_text(output).strip().splitlines() if l.strip()]
    if len(lines) < 2:
        return []
    body = "\n".join(lines[1:])
    body = re.sub(r"^\s*evidence\s*:\s*", "", body, flags=re.I)
    segs = re.findall(r'"([^"]{%d,})"|“([^”]{%d,})”|`([^`]{%d,})`' % (MIN_LEN, MIN_LEN, MIN_LEN), body)
    segs = [next(x for x in t if x) for t in segs]
    if not segs:
        segs = [body]
    out = []
    for s in segs:
        # 말줄임표로 이어 붙인 인용은 조각별로 검사
        for part in re.split(r"\.\.\.|…", s):
            part = _norm(part).strip(" .,:;-")
            if len(part) >= MIN_LEN:
                out.append(part)
    return out


def presence(output: str, log: str):
    """(점수 0~1 또는 None, 찾은 조각 수, 전체 조각 수)."""
    qs = quotes(output)
    if not qs:
        return None, 0, 0
    L = _norm(log)
    found = sum(1 for q in qs if q in L)
    return found / len(qs), found, len(qs)


GENERIC = [
    r"(?:##\[error\])?\s*process completed with exit code \d+\.?",
    r"fail(?:ed)?\.?", r"error\.?", r"error: build failed\.?",
    r"make(?:\[\d+\])?: \*\*\* \[[^\]]*\] error \d+",
    r"exit(?:ed)? (?:with )?(?:status|code) \d+\.?", r"command failed with exit code \d+\.?",
]
GENERIC_RE = [re.compile(g) for g in GENERIC]


def informative(output: str):
    """인용이 '일반적인 종료 줄'(exit code N, FAIL, make Error N, Build failed)뿐이면 0, 하나라도 원인을 담은 줄이 있으면 1.
    2026-10-20 보정 데이터(128호출)에서 사람(Claude)이 '무효'로 본 15건 중 다수가 이런 일반 줄뿐인 인용이었다. 인용이 없으면 None."""
    qs = quotes(output)
    if not qs:
        return None
    for q in qs:
        if not any(g.fullmatch(q.strip(" .:;-")) for g in GENERIC_RE):
            return 1.0
    return 0.0


def flags(output: str, log: str):
    """사람 검토 우선순위 신호(본문 없이 불리언만 남겨 DB 에 저장할 수 있다, #244). 인용이 없으면 None."""
    pres, _, _ = presence(output, log)
    inf = informative(output)
    if pres is None or inf is None:
        return None
    return {"quote_not_in_log": pres < 1.0, "generic_evidence_only": inf == 0.0}


def rule_score(output: str, log: str):
    """규칙 점수 = 인용이 로그에 있는 비율 × 원인을 담은 줄이 있는가. 한쪽이라도 측정 불가면 None."""
    pres, _, _ = presence(output, log)
    inf = informative(output)
    if pres is None or inf is None:
        return None
    return pres * inf


# ------------------------------------------------------------------ 가중치 (보정 결과)
WEIGHTS_PATH = pathlib.Path(__file__).with_name("evidence_weights.json")


def load_weights() -> dict:
    """보정된 가중치. 파일이 없으면 판정만(w_rule=0) 쓰던 이전 동작과 같다."""
    if WEIGHTS_PATH.exists():
        return json.loads(WEIGHTS_PATH.read_text(encoding="utf-8"))
    return {"w_rule": 0.0, "w_judge": 1.0, "weak_threshold": 0.20, "version": "default"}


def combine(rule_score, judge_score, w=None):
    """규칙 점수와 판정 점수를 가중 평균한다. 한쪽이 없으면 있는 쪽만 쓴다."""
    w = w or load_weights()
    parts = [(w["w_rule"], rule_score), (w["w_judge"], judge_score)]
    parts = [(wt, v) for wt, v in parts if v is not None and wt > 0]
    if not parts:
        return None
    tot = sum(wt for wt, _ in parts)
    return sum(wt * v for wt, v in parts) / tot


def is_weak(score, w=None):
    """결합 근거 점수가 약한가(표시용). 점수가 없으면 None."""
    if score is None:
        return None
    w = w or load_weights()
    return score < w.get("weak_threshold", 0.20)
