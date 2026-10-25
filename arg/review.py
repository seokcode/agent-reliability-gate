"""사람 검토 우선순위. 정답 없이 운영에서 알 수 있는 신호(반복 불일치, 고위험 예측, other 예측)로 케이스를 줄 세운다.
가중치는 arg/human_priority_weights.json(실제 로그 536건에서 오답을 예측하도록 맞춘 값). 점수는 순위용이며 확률이 아니다."""
from __future__ import annotations

import collections
import json
import pathlib

from . import router

_W = pathlib.Path(__file__).with_name("human_priority_weights.json")


def top_fraction() -> float:
    return float(json.loads(_W.read_text(encoding="utf-8")).get("route_top_fraction", 0.15))


def candidates(result: dict, top: float | None = None) -> list[dict]:
    """정규화 결과(run + cases)에서 사람 검토 후보를 우선순위 내림차순으로 돌려준다.
    quote_not_in_log·generic_evidence_only 는 응답 본문이 필요해 DB 요약에서는 계산하지 않는다(본문을 저장하지 않으므로)."""
    by: dict[str, list[str]] = collections.defaultdict(list)
    for c in result.get("cases", []):
        if c.get("prediction") is not None:
            by[c["case_id"]].append(c["prediction"])
    rows = []
    for cid, preds in by.items():
        majority = collections.Counter(preds).most_common(1)[0][0]
        score = router.human_priority(
            repeat_inconsistent=len(set(preds)) > 1,
            high_risk_prediction=majority in router.HIGH_RISK,
            quote_not_in_log=False,
            generic_evidence_only=False,
            predicted_other=(majority == "other"),
        )
        rows.append({"case_id": cid, "priority": round(score, 4), "majority_prediction": majority,
                     "repeat_inconsistent": len(set(preds)) > 1, "predictions": preds})
    rows.sort(key=lambda r: (-r["priority"], r["case_id"]))
    frac = top_fraction() if top is None else top
    k = max(1, int(round(len(rows) * frac))) if rows else 0
    return rows[:k]
