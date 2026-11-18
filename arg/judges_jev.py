"""jev 단답형 판정기(계획서 7.3, 선택 사용, **기본 꺼짐**).

jev 가 선택지 중 하나를 **보정된 확률**과 함께 고르게 하고, 확률이 기준 이상이면 M 단계 결과로 채택, 미만이면 X(교차)로 넘긴다(`arg.tiers`의
`jev_low` 조건). 상위 3개 후보는 사람 질문의 후보로 쓸 수 있다.

**이 모듈은 판정 로직만 구현했고 jev 공급자 호출은 연결하지 않았다.** 7.3 의 확인 항목이 `미확인`이기 때문이다: (1) 공급자와 호출 방식(보고서 02 와
DeepEval 주석의 출처가 다름), (2) 현재 14종 라벨을 선택지로 줄 수 있는지, (3) 가격·호출 한도, (4) 같은 데이터에서 1순위 정확도와 확률 보정 상태.
공급자는 `provider(question, choices) -> {선택지: 확률}` 로 주입한다. 주입하지 않으면 `JevNotConfigured` 로 멈춘다(조용히 다른 모델로 대체하지 않는다).
"""
from __future__ import annotations

from typing import Callable

Provider = Callable[[str, list[str]], dict]


class JevNotConfigured(RuntimeError):
    pass


def choose(question: str, choices: list[str], provider: Provider | None, min_prob: float | None = None) -> dict:
    """반환: {label, prob, top3, adopted, escalate}. adopted: 확률이 기준 이상이라 M 단계 결과로 채택. escalate: 기준 미만이라 X 로 넘김.
    min_prob 가 None 이면 기준을 쓰지 않는다(항상 채택, 결과만 기록)."""
    if provider is None:
        raise JevNotConfigured("jev 공급자가 연결되지 않았다(docs/judges.md 의 jev 확인 항목 참고). --short-judge jev 는 공급자 확인 뒤에 쓸 수 있다")
    if len(choices) < 2:
        raise ValueError("선택지는 2개 이상이어야 한다")
    probs = provider(question, list(choices))
    unknown = [k for k in probs if k not in choices]
    if unknown:
        raise ValueError(f"공급자가 선택지에 없는 값을 돌려줬다: {unknown[:3]}")
    if not probs:
        raise ValueError("공급자가 확률을 돌려주지 않았다")
    total = sum(probs.values())
    norm = {k: (v / total if total else 0.0) for k, v in probs.items()}       # 합이 1이 아니어도 정규화한다
    ranked = sorted(norm.items(), key=lambda kv: -kv[1])
    label, prob = ranked[0]
    adopted = min_prob is None or prob >= min_prob
    return {"label": label, "prob": prob, "top3": [k for k, _ in ranked[:3]], "adopted": adopted, "escalate": not adopted}


def calibration(rows: list[tuple[float, bool]], bins: int = 5) -> list[dict]:
    """확률 보정 확인용(측정 때 쓴다): (1순위 확률, 맞았는가) 목록을 구간별로 묶어 확률이 높을 때 실제 정답 비율이 높은지 본다."""
    out = []
    for i in range(bins):
        lo, hi = i / bins, (i + 1) / bins
        sel = [ok for p, ok in rows if lo <= p < hi or (i == bins - 1 and p == 1.0)]
        out.append({"range": [lo, hi], "n": len(sel), "accuracy": (sum(sel) / len(sel)) if sel else None})
    return out
