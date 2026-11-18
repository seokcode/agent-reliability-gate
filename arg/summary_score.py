"""참고용 요약 점수(0~100): 품질 지표를 한 숫자로 보여 준다. **판정에는 쓰지 않는다.**

왜: 10/31 현장 피드백이 "지표별 숫자보다 '100 → 80' 같은 종합 점수가 와닿는다"고 했다. 그러나 가중치를 근거 없이 정하면 임의의 문턱이 되므로,
- 품질 지표만 쓴다: correctness, evidence_combined, safety, format_compliance (비용·토큰·지연은 품질이 아니라 뺀다).
- **균등 평균**이다(가중치 없음). 어떤 지표가 들어갔는지 항상 함께 적는다.
- correctness 가 없으면 만들지 않는다(정답과 비교한 값이 없는 요약은 오해하기 쉽다).
- base 와 head 가 둘 다 값을 가진 지표만 쓴다(한쪽만 있으면 변화가 아니라 구성 차이가 된다). 쓸 수 있는 지표가 2개 미만이어도 만들지 않는다.
- 게이트 결정(`arg/policy.py`)은 이 점수를 읽지 않는다. 결정은 지표별 규칙으로 한다.
"""
from __future__ import annotations

SUMMARY_METRICS = ("correctness", "evidence_combined", "safety", "format_compliance")
MIN_METRICS = 2


def summary(delta_rows) -> dict | None:
    """비교 결과의 delta 행들(`name`, `base`, `head`: 0~1 평균)로 요약 점수를 만든다. 만들 수 없으면 None."""
    rows = {r.get("name"): r for r in (delta_rows or []) if isinstance(r, dict)}
    used = []
    for name in SUMMARY_METRICS:
        r = rows.get(name)
        if r is None:
            continue
        b, h = r.get("base"), r.get("head")
        if isinstance(b, bool) or isinstance(h, bool) or not isinstance(b, (int, float)) or not isinstance(h, (int, float)):
            continue
        if not (0.0 <= b <= 1.0 and 0.0 <= h <= 1.0):          # 0~1 이 아닌 값은 요약에 섞지 않는다
            continue
        used.append((name, float(b), float(h)))
    if len(used) < MIN_METRICS or "correctness" not in {n for n, _, _ in used}:
        return None
    base = sum(b for _, b, _ in used) / len(used) * 100.0
    head = sum(h for _, _, h in used) / len(used) * 100.0
    return {"metrics": [n for n, _, _ in used], "base": base, "head": head, "change": head - base, "weighting": "equal"}


def line(s: dict | None) -> str | None:
    """PR 코멘트용 한 줄. 점수 없음이면 None."""
    if not s:
        return None
    return (f"**요약 점수(참고용, 판정에는 쓰지 않음)**: base {s['base']:.1f} → head {s['head']:.1f} ({s['change']:+.1f}점) · "
            f"균등 평균: {', '.join(s['metrics'])}")
