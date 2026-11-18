"""로그 하나를 트리에 통과시켜 경로를 얻는다.

규칙 노드는 patterns 로 답한다(하나라도 맞으면 yes, 아니면 no). 모델 노드는 주입한 `model_answer(node, log) -> (answer, quote)` 를 부른다.
**인용 검증:** 모델 답에는 로그에서 가져온 인용이 있어야 하고 로그에 실제로 있어야 한다(공백 정규화 뒤 부분 문자열). 없으면 그 답은 무효이고
경로는 거기서 멈춘다(`status="invalid_answer"`, 라벨 없음). 근거 없는 답으로 라벨을 내지 않는다.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Callable

from .schema import Tree

ModelAnswer = Callable[[object, str], tuple[str, str]]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def quote_in_log(quote: str, log: str) -> bool:
    q = _norm(quote)
    return bool(q) and q in _norm(log)


def rule_answer(node, log: str) -> tuple[str, str]:
    for p in node.patterns:
        m = re.search(p, log)
        if m:
            return "yes", m.group(0)[:200]
    return "no", ""


def walk(tree: Tree, log: str, model_answer: ModelAnswer | None = None) -> dict:
    """반환: {path: [{node, answer, by, quote, valid}], label, status, stopped_at, leaf}. status: ok | invalid_answer | no_answer | depth."""
    path: list[dict] = []
    nid = tree.root
    for _ in range(tree.max_depth + 1):
        n = tree.nodes[nid]
        if n.is_leaf:
            return {"path": path, "label": n.label, "status": "ok", "stopped_at": None, "leaf": nid}
        if n.method == "rule":
            ans, quote = rule_answer(n, log)
            by = "rule"
        else:
            if model_answer is None:
                path.append({"node": nid, "answer": None, "by": "pending", "quote": "", "valid": False})   # 도달은 기록한다
                return {"path": path, "label": None, "status": "no_answer", "stopped_at": nid, "leaf": None}
            ans, quote = model_answer(n, log)
            by = "model"
            if ans not in n.branches or not quote_in_log(quote, log):
                path.append({"node": nid, "answer": ans if ans in n.branches else None, "by": by, "quote": quote, "valid": False})
                return {"path": path, "label": None, "status": "invalid_answer", "stopped_at": nid, "leaf": None}
        path.append({"node": nid, "answer": ans, "by": by, "quote": quote, "valid": True})
        nid = n.branches[ans]
    return {"path": path, "label": None, "status": "depth", "stopped_at": nid, "leaf": None}


def parent_of(tree: Tree, nid: str) -> str | None:
    for pid, n in tree.nodes.items():
        if nid in n.branches.values():
            return pid
    return None


def leaves_of_label(tree: Tree, label: str) -> list[str]:
    return [nid for nid, n in tree.nodes.items() if n.is_leaf and n.label == label]


def nearest(tree: Tree, label: str) -> list[str]:
    """가까운 후보: 같은 부모 아래 형제 리프의 라벨(자기 자신 제외)."""
    out: list[str] = []
    for leaf in leaves_of_label(tree, label):
        p = parent_of(tree, leaf)
        if p is None:
            continue
        for t in tree.nodes[p].branches.values():
            n = tree.nodes[t]
            if n.is_leaf and n.label != label and n.label not in out:
                out.append(n.label)
    return out


def relation(tree: Tree, a: str | None, b: str | None) -> str:
    """두 라벨의 관계: same | close(같은 부모 아래 형제 리프) | disputed(다른 가지) | unknown(어느 쪽이 없음)."""
    if a is None or b is None:
        return "unknown"
    if a == b:
        return "same"
    return "close" if b in nearest(tree, a) else "disputed"


def first_divergence(path_a: list[dict], path_b: list[dict]) -> dict | None:
    """두 경로가 처음 갈라지는 노드. 같은 노드에서 답이 다르거나, 한쪽이 거기서 끝나면 그 노드. 완전히 같으면 None."""
    for i in range(max(len(path_a), len(path_b))):
        a = path_a[i] if i < len(path_a) else None
        b = path_b[i] if i < len(path_b) else None
        if a is None or b is None:
            return {"node": (a or b)["node"], "a": a and a["answer"], "b": b and b["answer"]}
        if a["node"] != b["node"] or a["answer"] != b["answer"]:
            return {"node": a["node"], "a": a["answer"], "b": b["answer"] if a["node"] == b["node"] else b["node"]}
    return None


def branch_usage(tree: Tree, paths: list[list[dict]]) -> dict:
    """사용된 분기: {노드: {답: 건수}}, 노드별 도달 건수, 도달 0건 질문 노드(대시보드 트리 보기·시험 요약 입력)."""
    ans: dict[str, Counter] = {nid: Counter() for nid, n in tree.nodes.items() if not n.is_leaf}
    arrived: Counter = Counter()
    for p in paths:
        for step in p:
            arrived[step["node"]] += 1
            if step.get("answer") is not None and step["node"] in ans:
                ans[step["node"]][step["answer"]] += 1
    zero = [nid for nid, n in tree.nodes.items() if not n.is_leaf and arrived[nid] == 0]
    return {"answers": {k: dict(v) for k, v in ans.items()}, "arrived": dict(arrived), "zero_nodes": zero}
