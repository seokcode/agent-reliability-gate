"""결정 트리 YAML 형식.

```yaml
version: 1
name: ci-failure
labels: [permission_denied, missing_secret_or_config, unspecified_failure]   # 이 트리가 나누는 후보 이름(사용자가 정할 수 있다)
root: q1
max_depth: 8                       # 선택. 기본 8
nodes:
  q1:                              # 질문 노드
    question: 도구가 출력한 실패 메시지 줄이 있는가
    method: rule                   # rule | model
    patterns: ["(?i)error|failed"] # rule 노드: 하나라도 맞으면 answer 'yes', 아니면 'no'
    branches: {yes: q2, no: leaf_unspecified}   # 답 -> 다음 노드 id
    source_rule: arg/labels.py:43  # 이 질문의 근거 규칙 출처(없으면 check 가 '근거 없음' 경고)
  leaf_unspecified:
    label: unspecified_failure     # 리프: 라벨
    template: "원인 줄: {quote}"    # 선택. 서술 기준 답 템플릿
    slots: [quote]                 # 템플릿에 쓰는 슬롯 이름
```
모델 노드는 `answers: [yes, no]`처럼 답 후보를 branches 키로 정한다. 키 목록이 곧 답 후보다.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
from dataclasses import dataclass, field

import yaml

DEFAULT_MAX_DEPTH = 8
METHODS = ("rule", "model")


class TreeError(ValueError):
    pass


@dataclass
class Node:
    id: str
    question: str = ""
    method: str = "model"
    patterns: list[str] = field(default_factory=list)
    branches: dict[str, str] = field(default_factory=dict)
    source_rule: str = ""
    label: str | None = None          # 리프이면 라벨
    template: str = ""
    slots: list[str] = field(default_factory=list)
    answer_help: dict[str, str] = field(default_factory=dict)   # 답 후보별 한 줄 정의(모델 노드 프롬프트에 들어간다)

    @property
    def is_leaf(self) -> bool:
        return self.label is not None


@dataclass
class Tree:
    name: str
    labels: list[str]
    root: str
    nodes: dict[str, Node]
    max_depth: int = DEFAULT_MAX_DEPTH
    version: int = 1

    def to_dict(self) -> dict:
        nodes = {}
        for nid, n in self.nodes.items():
            d: dict = {}
            if n.is_leaf:
                d["label"] = n.label
                if n.template:
                    d["template"] = n.template
                if n.slots:
                    d["slots"] = list(n.slots)
            else:
                d["question"] = n.question
                d["method"] = n.method
                if n.patterns:
                    d["patterns"] = list(n.patterns)
                d["branches"] = dict(n.branches)
                if n.answer_help:
                    d["answer_help"] = dict(n.answer_help)
            if n.source_rule:
                d["source_rule"] = n.source_rule
            nodes[nid] = d
        return {"version": self.version, "name": self.name, "labels": list(self.labels), "root": self.root,
                "max_depth": self.max_depth, "nodes": nodes}


class _Loader(yaml.SafeLoader):
    pass


def _no_dup(loader, node, deep=False):
    seen = set()
    for k, _ in node.value:
        key = loader.construct_object(k, deep=deep)
        if key in seen:
            raise TreeError(f"YAML 키가 중복됐다: {key!r} (id 중복은 허용하지 않는다)")
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


_Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _no_dup)


def _key(a) -> str:
    """YAML 1.1 은 `yes`/`no` 를 불리언으로 읽는다. 분기 키로는 문자열 yes/no 로 되돌린다."""
    if a is True:
        return "yes"
    if a is False:
        return "no"
    return str(a)


def parse(doc: dict) -> Tree:
    if not isinstance(doc, dict):
        raise TreeError("트리 문서는 YAML 객체여야 한다")
    for k in ("labels", "root", "nodes"):
        if k not in doc:
            raise TreeError(f"필수 항목이 없다: {k}")
    if not isinstance(doc["nodes"], dict) or not doc["nodes"]:
        raise TreeError("nodes 가 비어 있다")
    nodes: dict[str, Node] = {}
    for nid, d in doc["nodes"].items():
        if not isinstance(d, dict):
            raise TreeError(f"노드 {nid!r} 가 객체가 아니다")
        nodes[str(nid)] = Node(
            id=str(nid), question=str(d.get("question", "")), method=str(d.get("method", "model")),
            patterns=[str(p) for p in d.get("patterns", []) or []],
            branches={_key(a): str(t) for a, t in (d.get("branches") or {}).items()},
            source_rule=str(d.get("source_rule", "") or ""), label=(str(d["label"]) if d.get("label") is not None else None),
            template=str(d.get("template", "") or ""), slots=[str(s) for s in d.get("slots", []) or []],
            answer_help={_key(k): str(v) for k, v in (d.get("answer_help") or {}).items()})
    return Tree(name=str(doc.get("name", "tree")), labels=[str(x) for x in doc["labels"]], root=str(doc["root"]), nodes=nodes,
                max_depth=int(doc.get("max_depth", DEFAULT_MAX_DEPTH)), version=int(doc.get("version", 1)))


def loads(text: str) -> Tree:
    try:
        doc = yaml.load(text, Loader=_Loader)
    except yaml.YAMLError as e:
        raise TreeError(f"YAML 을 읽을 수 없다: {e}") from None
    return parse(doc)


def load(path) -> Tree:
    return loads(pathlib.Path(path).read_text(encoding="utf-8"))


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(tree: Tree) -> str:
    """트리 내용 지문. 노드 순서·주석·공백에는 영향받지 않는다."""
    return hashlib.sha256(_canon(tree.to_dict()).encode("utf-8")).hexdigest()[:16]


def label_set_digest(labels) -> str:
    """후보 이름 집합의 지문(순서 무관). 다르면 비교 불가."""
    return hashlib.sha256(_canon(sorted(set(labels))).encode("utf-8")).hexdigest()[:16]


def node_digest(tree: Tree, nid: str) -> str:
    """노드와 그 아래(도달 가능한 하위 노드)의 지문. 트리를 고쳐도 이 노드 아래가 같으면 같다(사람 답 재사용 기준)."""
    seen: dict = {}
    nodes = tree.to_dict()["nodes"]

    def visit(i: str):
        if i in seen or i not in tree.nodes:
            return
        seen[i] = nodes[i]
        for t in tree.nodes[i].branches.values():
            visit(t)

    visit(nid)
    return hashlib.sha256(_canon({"root": nid, "nodes": seen}).encode("utf-8")).hexdigest()[:16]
