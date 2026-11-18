"""`arg tree check`: 트리 구조 검증(코드, 모델 호출 없음).

오류(errors, 실행 불가): 시작 노드 없음, 존재하지 않는 분기 대상, 순환, 깊이 상한 초과, 도달 불가 노드, 후보 이름에 없는 리프 라벨,
리프에 도달하지 않는 후보 이름, 질문 노드에 분기 없음, 규칙 노드에 패턴 없음·정규식 오류, 템플릿 슬롯 미정의.
경고(warnings, 표시만): 같은 노드의 서로 다른 가지가 같은 라벨에 닿는 경우(자식 라벨 집합 겹침), 근거 규칙(source_rule) 없음.
"""
from __future__ import annotations

import re

from .schema import METHODS, Tree

_SLOT = re.compile(r"\{(\w+)\}")


def leaf_labels(tree: Tree, nid: str, _memo: dict | None = None, _stack: tuple = ()) -> set[str]:
    """노드 아래에서 닿을 수 있는 라벨 집합(순환은 무시)."""
    memo = {} if _memo is None else _memo
    if nid in memo:
        return memo[nid]
    n = tree.nodes.get(nid)
    if n is None or nid in _stack:
        return set()
    if n.is_leaf:
        memo[nid] = {n.label}
        return memo[nid]
    out: set[str] = set()
    for t in n.branches.values():
        out |= leaf_labels(tree, t, memo, _stack + (nid,))
    memo[nid] = out
    return out


def check(tree: Tree) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    nodes = tree.nodes
    if tree.root not in nodes:
        errors.append(f"시작 노드 `{tree.root}` 가 nodes 에 없다")
        return {"ok": False, "errors": errors, "warnings": warnings, "reachable": [], "depth": 0}
    for nid, n in nodes.items():
        if n.is_leaf:
            if n.label not in tree.labels:
                errors.append(f"리프 `{nid}` 의 라벨 `{n.label}` 이 labels 에 없다")
            for s in _SLOT.findall(n.template):
                if s not in n.slots:
                    errors.append(f"리프 `{nid}` 템플릿 슬롯 `{s}` 가 slots 에 정의되지 않았다")
            continue
        if not n.question.strip():
            errors.append(f"노드 `{nid}` 에 question 이 없다")
        if n.method not in METHODS:
            errors.append(f"노드 `{nid}` method 는 {METHODS} 중 하나여야 한다: {n.method!r}")
        if len(n.branches) < 2:
            errors.append(f"노드 `{nid}` 는 분기가 2개 이상이어야 한다(질문 노드)")
        if n.method == "rule":
            if not n.patterns:
                errors.append(f"규칙 노드 `{nid}` 에 patterns 가 없다")
            if set(n.branches) != {"yes", "no"}:
                errors.append(f"규칙 노드 `{nid}` 의 분기 키는 yes, no 여야 한다")
            for p in n.patterns:
                try:
                    re.compile(p)
                except re.error as e:
                    errors.append(f"규칙 노드 `{nid}` 정규식 오류 {p!r}: {e}")
        for k in n.answer_help:
            if k not in n.branches:
                errors.append(f"노드 `{nid}` answer_help 의 `{k}` 가 분기에 없다")
        for ans, t in n.branches.items():
            if t not in nodes:
                errors.append(f"노드 `{nid}` 분기 `{ans}` 의 대상 `{t}` 가 없다")
        if not n.source_rule:
            warnings.append(f"노드 `{nid}` 근거 없음: source_rule 이 비어 있다")
    reach: set[str] = set()
    max_depth = 0
    cyc: list[str] = []

    def dfs(nid: str, stack: tuple[str, ...]):
        nonlocal max_depth
        if nid not in nodes:
            return
        if nid in stack:
            cyc.append(" -> ".join(stack[stack.index(nid):] + (nid,)))
            return
        reach.add(nid)
        max_depth = max(max_depth, len(stack) + 1)
        for t in nodes[nid].branches.values():
            dfs(t, stack + (nid,))

    dfs(tree.root, ())
    for c in cyc[:3]:
        errors.append(f"순환이 있다: {c}")
    if max_depth > tree.max_depth:
        errors.append(f"깊이 {max_depth} 가 상한 {tree.max_depth} 를 넘는다")
    for nid in nodes:
        if nid not in reach:
            errors.append(f"노드 `{nid}` 는 시작 노드에서 도달할 수 없다")
    reached_labels = {nodes[n].label for n in reach if nodes[n].is_leaf}
    for lab in tree.labels:
        if lab not in reached_labels:
            errors.append(f"후보 이름 `{lab}` 에 닿는 리프가 없다")
    memo: dict = {}
    for nid in reach:
        n = nodes[nid]
        if n.is_leaf or len(n.branches) < 2:
            continue
        seen: dict[str, str] = {}
        for ans, t in n.branches.items():
            for lab in leaf_labels(tree, t, memo):
                if lab in seen and seen[lab] != ans:
                    warnings.append(f"노드 `{nid}` 의 가지 `{seen[lab]}` 와 `{ans}` 가 같은 라벨 `{lab}` 에 닿는다(자식 라벨 집합 겹침)")
                seen.setdefault(lab, ans)
    return {"ok": not errors, "errors": errors, "warnings": sorted(set(warnings)), "reachable": sorted(reach), "depth": max_depth}
