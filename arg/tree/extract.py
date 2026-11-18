"""서술형 출력에서 노드별 답을 뽑아 같은 트리로 경로를 얻는다(계획서 8.4, 7.4).

추출은 주입한 `llm(model, prompt) -> text` 가 하고 **고정 JSON 형식**으로만 답하게 한다(형식 오류를 줄이는 방법: 자유 문장 대신 노드 id → {answer, quote}).
각 답은 (1) 그 노드의 분기 키 중 하나여야 하고 (2) 인용이 근거 텍스트(로그가 있으면 로그, 없으면 서술 본문)에 실제로 있어야 유효하다.
유효하지 않거나 서술에 없는 노드는 '답 없음'으로 기록하고 경로를 거기서 멈춘다(라벨 없음 -> other 또는 사람 검토 후보).
"""
from __future__ import annotations

import json
import re
from typing import Callable

from .schema import Tree
from .walk import first_divergence, quote_in_log, rule_answer

LLM = Callable[[str, str], str]


def build_extract_prompt(tree: Tree, narrative: str) -> str:
    qs = []
    for nid, n in tree.nodes.items():
        if not n.is_leaf:
            qs.append(f'- {nid}: {n.question} (답 후보: {", ".join(n.branches)})')
    return ("아래 서술이 각 질문에 어떻게 답하는지만 뽑는다. 서술에 없는 질문은 포함하지 않는다. 지어내지 않는다.\n"
            "각 답에는 서술이 근거로 든 원문 인용(로그에서 가져온 문자열)을 그대로 붙인다.\n\n"
            f"질문:\n" + "\n".join(qs) + f"\n\n서술:\n{narrative.strip()}\n\n"
            '출력은 JSON 객체 하나만: {"<노드 id>": {"answer": "<답 후보 중 하나>", "quote": "<인용>"}}\n')


def parse_extraction(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {}
    try:
        d = json.loads(m.group(0))
    except ValueError:
        return {}
    return {str(k): {"answer": str(v.get("answer", "")), "quote": str(v.get("quote", ""))} for k, v in d.items() if isinstance(v, dict)}


def path_from_extraction(tree: Tree, extraction: dict, evidence: str, log: str | None = None) -> dict:
    """추출 결과로 경로를 만든다. 규칙 노드이고 로그가 있으면 서술 대신 로그에 패턴을 적용해 답한다(결정적)."""
    path: list[dict] = []
    nid = tree.root
    for _ in range(tree.max_depth + 1):
        n = tree.nodes[nid]
        if n.is_leaf:
            return {"path": path, "label": n.label, "status": "ok", "stopped_at": None}
        if n.method == "rule" and log is not None:
            ans, quote = rule_answer(n, log)
            path.append({"node": nid, "answer": ans, "by": "rule", "quote": quote, "valid": True})
            nid = n.branches[ans]
            continue
        e = extraction.get(nid)
        if not e:
            path.append({"node": nid, "answer": None, "by": "extract", "quote": "", "valid": False})
            return {"path": path, "label": None, "status": "no_answer", "stopped_at": nid}
        ok = e["answer"] in n.branches and quote_in_log(e["quote"], evidence)
        path.append({"node": nid, "answer": e["answer"] if e["answer"] in n.branches else None, "by": "extract", "quote": e["quote"], "valid": ok})
        if not ok:
            return {"path": path, "label": None, "status": "invalid_answer", "stopped_at": nid}
        nid = n.branches[e["answer"]]
    return {"path": path, "label": None, "status": "depth", "stopped_at": nid}


def path_from_narrative(tree: Tree, narrative: str, llm: LLM, model: str, log: str | None = None) -> dict:
    ex = parse_extraction(llm(model, build_extract_prompt(tree, narrative)))
    res = path_from_extraction(tree, ex, evidence=log if log is not None else narrative, log=log)
    res["extraction_nodes"] = sorted(ex)
    return res


def compare_to_reference(reference_path: list[dict], agent_path: list[dict]) -> dict | None:
    """기준 경로와 비교해 처음 갈라지는 노드를 기록한다(같으면 None)."""
    return first_divergence(reference_path, agent_path)
