"""기준 답(계획서 6.2): 정답 라벨 없이도 base·head 를 같은 기준으로 비교하기 위해 케이스마다 만드는 답.

기록 필드: case_id, log_digest, label, nearest, path, status, source, tree_digest, label_set_digest.
- status: exact(규칙 또는 두 모델이 같은 리프) | close(같은 부모 아래 형제 리프로 갈림, 허용 집합이 있음) | disputed(다른 가지로 갈림)
          | human(사람이 확정) | pending(사람 검토 상한으로 미확정)
- source: user_label(사용자가 준 정답, 우선) | human_review(사람이 확인) | model(단계 판정·트리)
- 점수: strict(label 과 일치)가 게이트, lenient(허용 집합 안)는 참고.
- 비교: base 와 head 는 같은 기준 답·같은 트리 지문·같은 라벨 집합이어야 한다. 다르면 비교 불가.
"""
from __future__ import annotations

import hashlib
from collections import Counter

STATUSES = ("exact", "close", "disputed", "human", "pending")
SOURCES = ("user_label", "human_review", "model")


def log_digest(log: str) -> str:
    return hashlib.sha256(" ".join((log or "").split()).encode("utf-8")).hexdigest()[:16]


def derive_status(main_label: str | None, cross_label: str | None = None, tree=None, rule_decided: bool = False,
                  close_flag: bool = False) -> str:
    """단계 판정 결과에서 상태를 정한다. 규칙이 정했으면 exact. 교차가 없으면(조건에 안 걸림) 메인 결과를 exact 로 본다(경고 표시가 없는 경우).
    교차가 있으면 같으면 exact, 다르면 트리가 있을 때 형제 리프면 close, 그 밖에는 disputed. 메인이 '가깝다'고 표시했으면 close."""
    if main_label is None:
        return "pending"
    if rule_decided:
        return "exact"
    if cross_label is None:
        return "close" if close_flag else "exact"
    if cross_label == main_label:
        return "close" if close_flag else "exact"
    if tree is not None:
        from .tree.walk import relation
        return "close" if relation(tree, main_label, cross_label) == "close" else "disputed"
    return "disputed"


def make(case_id: str, log: str, label: str | None, status: str, source: str = "model", nearest=(), path=None,
         tree_digest: str | None = None, label_set_digest: str | None = None) -> dict:
    if status not in STATUSES:
        raise ValueError(f"status 는 {STATUSES} 중 하나: {status!r}")
    if source not in SOURCES:
        raise ValueError(f"source 는 {SOURCES} 중 하나: {source!r}")
    if status == "human" and source == "model":
        raise ValueError("status human 은 source 가 user_label 또는 human_review 여야 한다")
    return {"case_id": case_id, "log_digest": log_digest(log), "label": label, "nearest": list(nearest), "path": path or [],
            "status": status, "source": source, "tree_digest": tree_digest, "label_set_digest": label_set_digest}


def from_user_label(case_id: str, log: str, label: str, tree=None, tree_digest=None, label_set_digest=None) -> dict:
    """사용자가 준 정답은 우선한다(status human, source user_label)."""
    near = []
    if tree is not None:
        from .tree.walk import nearest
        near = nearest(tree, label)
    return make(case_id, log, label, "human", "user_label", near, None, tree_digest, label_set_digest)


def allowed_set(ref: dict) -> set[str]:
    return ({ref["label"]} | set(ref.get("nearest") or [])) if ref.get("label") else set()


def score(ref: dict, pred: str | None) -> dict:
    """strict/lenient. 기준 답이 pending 이거나 label 이 없으면 점수에서 제외(None)."""
    if ref.get("status") == "pending" or ref.get("label") is None or pred is None:
        return {"strict": None, "lenient": None}
    s = pred == ref["label"]
    return {"strict": s, "lenient": s or pred in allowed_set(ref)}


def comparable(base_refs: list[dict], head_refs: list[dict]) -> dict:
    """base·head 가 같은 기준 답 집합을 쓰는지. {ok, reasons}. 케이스 id 집합, 트리 지문, 라벨 집합 지문, 라벨이 모두 같아야 한다."""
    reasons = []
    b = {r["case_id"]: r for r in base_refs}
    h = {r["case_id"]: r for r in head_refs}
    if set(b) != set(h):
        reasons.append(f"기준 답의 케이스 집합이 다르다(base {len(b)}건, head {len(h)}건)")
    for key, name in (("tree_digest", "트리 지문"), ("label_set_digest", "라벨 집합 지문")):
        if {r.get(key) for r in b.values()} != {r.get(key) for r in h.values()}:
            reasons.append(f"{name} 이 base 와 head 에서 다르다")
    diff = [k for k in b if k in h and b[k]["label"] != h[k]["label"]]
    if diff:
        reasons.append(f"같은 케이스의 기준 라벨이 다르다({len(diff)}건)")
    return {"ok": not reasons, "reasons": reasons}


def distribution(refs: list[dict]) -> dict:
    """보고서 표시용: status별·source별 건수와 미확정 수(점수에서 제외됨)."""
    st = Counter(r["status"] for r in refs)
    so = Counter(r["source"] for r in refs)
    return {"total": len(refs), "by_status": {k: st.get(k, 0) for k in STATUSES}, "by_source": {k: so.get(k, 0) for k in SOURCES},
            "pending": st.get("pending", 0)}


def scored_accuracy(refs: list[dict], preds: dict[str, str | None]) -> dict:
    """한 쪽(base 또는 head)의 strict·lenient 정확도. pending·예측 없는 케이스는 분모에서 뺀다."""
    n = s = ln = 0
    for r in refs:
        sc = score(r, preds.get(r["case_id"]))
        if sc["strict"] is None:
            continue
        n += 1
        s += bool(sc["strict"])
        ln += bool(sc["lenient"])
    return {"n": n, "strict": (s / n) if n else None, "lenient": (ln / n) if n else None, "excluded": len(refs) - n}
