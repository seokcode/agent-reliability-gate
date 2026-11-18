"""단답형/서술형 구분과 단답형 채점(계획서 7절, 안건 4).

- 단답형(`short`): 정해진 값 중 하나(라벨, 예/아니오, 선택지)라 기준 답과 바로 비교한다(strict/lenient).
- 서술형(`narrative`): 문장이라 바로 비교하지 못한다. 결정 트리 경로로 라벨링한 뒤 비교한다(`arg.tree.extract`).

유형 결정: 사용자가 `AnswerSpec(answer_type=...)` 로 선언하면 그대로 쓴다. 선언이 없으면(auto) 출력이 허용 값 중 하나로 파싱될 때 short, 아니면
narrative 이고 **판정 근거(basis)를 결과에 남긴다.** 한 출력에 라벨 필드와 긴 설명이 섞이면 `mixed`: 라벨은 단답형, 설명은 서술형으로 나눠 다룬다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

EXPLANATION_MIN_CHARS = 40       # 라벨 필드 말고 이만큼 긴 문자열 필드가 있으면 설명(서술)이 섞인 것으로 본다
EXPLANATION_KEYS = ("explanation", "reason", "reasoning", "summary", "description", "recommendation", "fix")


@dataclass
class AnswerSpec:
    answer_type: str = "auto"                      # short | narrative | auto
    allowed: list[str] = field(default_factory=list)   # 단답형 허용 값(라벨 집합 등)
    label_field: str = "label"

    def __post_init__(self):
        if self.answer_type not in ("short", "narrative", "auto"):
            raise ValueError(f"answer_type 은 short|narrative|auto 중 하나: {self.answer_type!r}")


def _json_obj(text: str):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def validate_output(text: str, spec: AnswerSpec) -> list[str]:
    """단답형 출력 스키마 검증. 문제 목록(없으면 []). 허용 값이 없으면 값 검사는 하지 않는다."""
    d = _json_obj(text)
    if d is None:
        v = text.strip().strip("`'\" .")
        return [] if (not spec.allowed or v in spec.allowed) else [f"허용 값이 아니다: {v[:60]!r}"]
    if spec.label_field not in d:
        return [f"필드 `{spec.label_field}` 가 없다"]
    v = d[spec.label_field]
    if spec.allowed and v not in spec.allowed:
        return [f"`{spec.label_field}` 값 {str(v)[:60]!r} 가 허용 값이 아니다"]
    return []


def classify(text: str, spec: AnswerSpec) -> dict:
    """출력의 유형을 정한다. 반환: {type: short|narrative|mixed, basis, value, explanation}."""
    if spec.answer_type == "narrative":
        return {"type": "narrative", "basis": "declared", "value": None, "explanation": text.strip()}
    d = _json_obj(text)
    value = None
    if d is not None and spec.label_field in d and isinstance(d[spec.label_field], str):
        value = d[spec.label_field].strip()
    elif d is None:
        t = text.strip().strip("`'\" .")
        if t and (not spec.allowed or t in spec.allowed) and "\n" not in t and len(t) <= 80:
            value = t
    ok = value is not None and (not spec.allowed or value in spec.allowed)
    if spec.answer_type == "short":
        return {"type": "short", "basis": "declared", "value": value if ok else None, "explanation": None,
                "problems": [] if ok else (validate_output(text, spec) or ["값을 읽지 못했다"])}
    if ok:
        expl = None
        if d is not None:
            for k in EXPLANATION_KEYS:
                if isinstance(d.get(k), str) and len(d[k]) >= EXPLANATION_MIN_CHARS:
                    expl = d[k]
                    break
        if expl:
            return {"type": "mixed", "basis": "inferred: 허용 값 라벨 필드 + 긴 설명 필드", "value": value, "explanation": expl}
        return {"type": "short", "basis": "inferred: 출력이 허용 값 하나로 파싱됨", "value": value, "explanation": None}
    return {"type": "narrative", "basis": "inferred: 허용 값 하나로 파싱되지 않음", "value": None, "explanation": text.strip()}


def score_short(pred: str | None, gold: str | None, allowed_set=()) -> dict:
    """strict: 기준 답과 같음. lenient: 기준 답 또는 허용 집합(같은 부모 아래 형제 리프 등) 안. 게이트는 strict, lenient 는 참고.
    pred 또는 gold 가 없으면 점수를 내지 않는다(None)."""
    if pred is None or gold is None:
        return {"strict": None, "lenient": None}
    strict = pred == gold
    return {"strict": strict, "lenient": strict or pred in set(allowed_set)}
