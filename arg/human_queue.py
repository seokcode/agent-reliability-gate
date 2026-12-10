"""사람 질문 선별과 답 재사용(계획서 5.3): 사람 검토를 최소화한다.

필수 질문(답이 없으면 `pending`)
1. 영향 기반: base 답과 head 답이 같으면 기준 답과 무관하게 점수 차이가 없으므로 묻지 않는다(점수에서도 뺀다).
2. 최악·최선 범위: 미확정 건이 head 에 가장 불리/유리하게 확정된다고 가정해 하락 범위를 계산한다. 범위가 임계값에 걸칠 때만 묻는다.
3. 묶기와 재사용: 같은 로그 지문은 한 번만 묻고, 사람 답은 (로그 지문, 노드 지문)으로 저장해 재사용한다.
4. 상한: 실행당 질문 건수 상한(D-2, 기본 20), 초과분은 pending, 영향이 큰 순으로만 묻는다.
검토용 표본(`review_sample`)은 답하지 않아도 판정이 진행된다: 기준 답이 모델이 만든 것인 건을 우선순위 표대로 고르고, 마지막에 조건에 안 걸린 건 중
무작위 몇 건(오류율 추정용)을 더한다. 이 모듈은 선별 계산만 하고 화면·DB 는 모른다.
"""
from __future__ import annotations

import hashlib
import json
import pathlib

DEFAULT_CAP = 20
DEFAULT_SAMPLE_N = 5
# 영향 큰 순서의 상태 우선순위(작을수록 먼저): disputed, close, pending
_STATUS_RANK = {"disputed": 0, "close": 1, "pending": 2}


def has_impact(item: dict) -> bool:
    """base 와 head 답이 다르면 점수에 영향이 있다."""
    return item.get("base_label") != item.get("head_label")


def needs_answer(item: dict) -> bool:
    """사람 답이 필요한 상태인가: 이미 사람이 확정했거나 사용자 라벨이면 필요 없다."""
    return item.get("status") in ("close", "disputed", "pending") and item.get("source") not in ("user_label", "human_review")


def delta_range(items: list[dict]) -> dict:
    """base·head 정확도 차이(head - base, %p)의 최악·최선 범위.
    확정 건(status exact/human 등)은 기준 label 로 채점하고, 미확정 건(needs_answer)은 기준 답이 base 나 head 어느 쪽 답으로든 확정될 수 있다고 본다.
    base 답과 head 답이 같은 미확정 건은 영향이 없다(두 쪽 모두 같은 점수)."""
    n_known = known_b = known_h = undecided = 0
    for it in items:
        if needs_answer(it):
            if has_impact(it):
                undecided += 1       # 영향 있는 미확정: 기준 답이 base 쪽이면 head 만 틀리고(-1), head 쪽이면 head 만 맞는다(+1)
            continue                 # 영향 없는 미확정은 두 쪽 점수가 같아 분모에서도 뺀다
        if it.get("label") is None:
            continue
        n_known += 1
        known_b += it.get("base_label") == it["label"]
        known_h += it.get("head_label") == it["label"]
    n = n_known + undecided
    if n == 0:
        return {"n": 0, "worst_pp": None, "best_pp": None, "undecided_with_impact": 0}
    d = known_h - known_b
    return {"n": n, "worst_pp": (d - undecided) / n * 100, "best_pp": (d + undecided) / n * 100, "undecided_with_impact": undecided}


def range_needs_human(items: list[dict], max_drop_pp: float) -> bool:
    """범위가 허용 하락(음수 임계값 -max_drop_pp)에 걸칠 때만 묻는다. 최악도 허용 안이거나, 최선도 허용 밖이면 결정이 같아 묻지 않는다."""
    r = delta_range(items)
    if r["worst_pp"] is None:
        return False
    thr = -abs(max_drop_pp)
    return r["worst_pp"] < thr <= r["best_pp"]


def _priority(item: dict) -> tuple:
    return (_STATUS_RANK.get(item.get("status"), 9), -int(bool(item.get("high_risk"))), item.get("evidence_score") if item.get("evidence_score") is not None else 1.0)


def select_questions(items: list[dict], cap: int = DEFAULT_CAP, store: "HumanStore | None" = None, node: str = "") -> dict:
    """필수 질문을 고른다. items: [{case_id, log_digest, status, source, base_label, head_label, label, high_risk?, evidence_score?}].
    반환: {ask: [...], reused: [{case_id, answer}], skipped_no_impact, deferred(상한 초과 -> pending), groups}."""
    skipped = [it["case_id"] for it in items if needs_answer(it) and not has_impact(it)]
    candidates = [it for it in items if needs_answer(it) and has_impact(it)]
    reused, groups = [], {}
    for it in candidates:
        key = it["log_digest"]
        if store is not None:
            hit = store.get(key, node)
            if hit is not None:
                reused.append({"case_id": it["case_id"], "answer": hit})
                continue
        groups.setdefault(key, []).append(it)
    ordered = sorted(groups.values(), key=lambda g: min(_priority(x) for x in g))
    ask, deferred = [], []
    for g in ordered:
        rep = min(g, key=_priority)
        entry = {**rep, "also_cases": [x["case_id"] for x in g if x is not rep]}
        (ask if len(ask) < cap else deferred).append(entry)
    return {"ask": ask, "reused": reused, "skipped_no_impact": skipped, "deferred": deferred, "cap": cap,
            "groups": len(groups)}


def review_sample(items: list[dict], n: int = DEFAULT_SAMPLE_N, seed: int = 0) -> dict:
    """검토용 표본. 우선순위 1~4(영향 있는 모델 기준 답 -> close/disputed -> 고위험 -> 근거 점수 낮음) 순으로 n 건, 부족하면 5번(무작위, 오류율 추정용)을 더한다.
    1~4번만 보면 전체 오류율을 추정할 수 없으므로 random 표본을 따로 표시한다."""
    model_made = [it for it in items if it.get("source") == "model"]

    def rank(it):
        return (0 if has_impact(it) else 1, _STATUS_RANK.get(it.get("status"), 3), -int(bool(it.get("high_risk"))),
                it.get("evidence_score") if it.get("evidence_score") is not None else 1.0)
    flagged = [it for it in model_made if has_impact(it) or it.get("status") in ("close", "disputed") or it.get("high_risk")
               or (it.get("evidence_score") is not None and it["evidence_score"] < 0.2)]
    flagged.sort(key=rank)
    picked = flagged[:n]
    ids = {p["case_id"] for p in picked}
    rest = [it for it in model_made if it["case_id"] not in ids and it not in flagged]
    rest.sort(key=lambda it: hashlib.sha256(f"{seed}|{it['case_id']}".encode()).hexdigest())
    rand = rest[:max(1, n // 5)] if rest else []
    return {"priority": picked, "random": rand,
            "note": "random 표본의 오류율만 모델 기준 답 전체의 오류율 추정에 쓴다. 표본이 작으면 구간이 넓다."}


class HumanStore:
    """사람 답 저장·재사용(파일 기반 JSON). 키는 (로그 지문, 노드 지문). 노드 지문이 바뀌면 그 노드를 지나는 답만 무효가 된다.
    트리를 쓰지 않는 단답형은 node 를 빈 문자열로 둔다. DB 영속화(2-5)는 이 인터페이스 뒤에서 바꿀 수 있다."""

    def __init__(self, path):
        self.path = pathlib.Path(path)
        self._d = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    @staticmethod
    def _k(log_digest: str, node_digest: str) -> str:
        return f"{log_digest}|{node_digest}"

    def get(self, log_digest: str, node_digest: str = ""):
        e = self._d.get(self._k(log_digest, node_digest))
        return e["answer"] if e else None

    def put(self, log_digest: str, answer: str, node_digest: str = "", by: str = "", at: str = "") -> None:
        self._d[self._k(log_digest, node_digest)] = {"answer": answer, "by": by, "at": at}
        self.path.write_text(json.dumps(self._d, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")

    def __len__(self) -> int:
        return len(self._d)


def apply_answers(items: list[dict], answers: dict[str, str]) -> list[dict]:
    """사람 답({case_id: label})을 기준 답에 반영한다: status human, source human_review. 점수는 호출하는 쪽이 다시 계산한다."""
    out = []
    for it in items:
        if it["case_id"] in answers:
            it = {**it, "label": answers[it["case_id"]], "status": "human", "source": "human_review"}
        out.append(it)
    return out


def final_decision(model_score, score) -> str | None:
    """사람 점수가 사람에게 오기 전 점수와 같으면 upheld, 다르면 overturned(#336). 한쪽이 없으면 판단하지 않는다(None)."""
    if model_score is None or score is None:
        return None
    return "upheld" if float(score) == float(model_score) else "overturned"


def _parse(ts):
    import datetime as _d
    try:
        v = _d.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return v if v.tzinfo else v.replace(tzinfo=_d.timezone.utc)
    except (TypeError, ValueError):
        return None


def _q(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    return s[min(len(s) - 1, max(0, int(round(p * (len(s) - 1)))))]


def review_stats(records: list[dict]) -> dict:
    """사람 검토 기록 통계(#336): 원인별 건수, 상태별 건수, 대기 시간(큐 진입→답) 중앙값·p90, 사람 확정에서 뒤집힌 비율.
    시각이 없는 예전 기록은 대기 시간 분모에서 빠진다(0초로 세지 않는다). ARG 는 이 값으로 판단하지 않고 보여 주기만 한다."""
    import collections
    waits = []
    for r in records:
        q, a = _parse(r.get("queued_at")), _parse(r.get("answered_at"))
        if q and a and a >= q:
            waits.append((a - q).total_seconds())
    fin = [r for r in records if r.get("final_decision")]
    over = sum(1 for r in fin if r["final_decision"] == "overturned")
    return {"n": len(records), "by_status": dict(collections.Counter(r.get("status") for r in records)),
            "by_cause": dict(collections.Counter(r.get("cause") or "unknown" for r in records)),
            "wait_seconds": {"n": len(waits), "median": _q(waits, 0.5), "p90": _q(waits, 0.9)},
            "final": {"n": len(fin), "overturned": over, "overturn_rate": (over / len(fin)) if fin else None}}


def review_stats_markdown(s: dict) -> str:
    def h(v):
        return "—" if v is None else (f"{v / 3600:.1f}시간" if v >= 3600 else f"{v / 60:.0f}분")
    w, f = s["wait_seconds"], s["final"]
    return "\n".join([
        "## 사람 검토 통계", "",
        f"- 항목 {s['n']}건 · 상태 {s['by_status']} · 원인 {s['by_cause']}",
        f"- 대기 시간(큐 진입→답, 시각이 있는 {w['n']}건): 중앙값 {h(w['median'])}, p90 {h(w['p90'])}",
        f"- 사람 확정 {f['n']}건 중 ARG 점수를 뒤집은 것 {f['overturned']}건"
        + ("" if f["overturn_rate"] is None else f" ({f['overturn_rate']:.0%})")
        + (" · 표본이 작아 비율의 구간이 넓다" if 0 < f["n"] < 30 else "")])
