"""트리 시험 요약: 초안을 데이터에 돌려 사람이 수정할 근거를 보여 준다(계획서 8.3 4단계).

입력은 케이스별 `walk()` 결과(+선택: 규칙만 돌린 라벨, 모델이 낸 라벨, 정답 라벨). 모델 호출은 하지 않는다.
**수정은 수정용 분할로만, 점수는 검증용 분할로만** 낸다(`arg split`): 같은 데이터로 고치고 재면 점수가 부풀기 때문이다. 이 모듈은 분할을
강제하지 않고, 호출하는 쪽이 `split` 값을 요약에 적게 한다.
"""
from __future__ import annotations

from collections import Counter

from .schema import Tree, digest
from .walk import branch_usage

OTHER = "other"


def summarize(tree: Tree, results: list[dict], split: str | None = None, gold: dict[str, str] | None = None) -> dict:
    """results: [{id, label, path, status, rule_label?, model_label?}]."""
    n = len(results)
    labels = Counter(r.get("label") or "(없음)" for r in results)
    status = Counter(r.get("status", "ok") for r in results)
    usage = branch_usage(tree, [r.get("path", []) for r in results])
    disagree = [r["id"] for r in results if r.get("rule_label") and r.get("model_label") and r["rule_label"] != r["model_label"]]
    out = {
        "tree_digest": digest(tree), "split": split, "cases": n,
        "label_reach": dict(labels),
        "other_ratio": (labels.get(OTHER, 0) / n) if n else None,
        "no_label_ratio": (labels.get("(없음)", 0) / n) if n else None,
        "status": dict(status), "zero_nodes": usage["zero_nodes"], "usage": usage,
        "rule_model_disagreements": disagree,
        "unreached_labels": [lab for lab in tree.labels if labels.get(lab, 0) == 0],
    }
    if gold:
        scored = [r for r in results if r["id"] in gold]
        out["accuracy"] = (sum(1 for r in scored if r.get("label") == gold[r["id"]]) / len(scored)) if scored else None
        out["scored"] = len(scored)
        if split != "validation":
            out["warning"] = "수정용 분할로 잰 정확도다. 점수 주장에는 검증용 분할만 쓴다."
    return out


def render(s: dict) -> str:
    lines = [f"트리 시험 요약 (지문 {s['tree_digest']}, 분할 {s['split'] or '미지정'}, {s['cases']}건)"]
    lines.append("라벨별 도달: " + ", ".join(f"{k} {v}" for k, v in sorted(s["label_reach"].items(), key=lambda kv: -kv[1])))
    if s["other_ratio"] is not None:
        lines.append(f"other 비율 {s['other_ratio']:.1%}, 라벨 없음 {s['no_label_ratio']:.1%}")
    if s["zero_nodes"]:
        lines.append("도달 0건 질문 노드: " + ", ".join(s["zero_nodes"]))
    if s["unreached_labels"]:
        lines.append("한 건도 닿지 않은 후보 이름: " + ", ".join(s["unreached_labels"]))
    if s["rule_model_disagreements"]:
        lines.append(f"규칙과 모델이 갈린 케이스 {len(s['rule_model_disagreements'])}건")
    if s.get("warning"):
        lines.append("주의: " + s["warning"])
    return "\n".join(lines)
