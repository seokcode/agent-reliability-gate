"""트리 초안 생성(LLM) → 구조 검증(코드) → 교차 검토(지적만). 수정은 사람이 YAML 로 한다.

모델 호출은 주입한 `llm(model, prompt) -> text` 로만 한다(이 모듈은 네트워크를 모른다). 호출 비용은 호출하는 쪽(`arg tree draft`)이 사전 검증과
사용자 승인 뒤에 낸다. 생성이 검증에 실패하면 오류를 붙여 1회 다시 생성하고, 그래도 실패하면 `TreeError` 로 멈춘다.
초안은 승인 전까지 '초안'이다: 승인 안 된 트리로 실행하면 경고만 표시하고 판정은 차단하지 않는다(`arg.tree.approve`).
"""
from __future__ import annotations

import re
from typing import Callable

from .check import check
from .schema import Tree, TreeError, loads

LLM = Callable[[str, str], str]

FORMAT_SPEC = """\
YAML 형식(이 형식만 출력, 설명 문장 금지):
version: 1
name: <트리 이름>
labels: [<후보 이름 목록>]
root: <시작 노드 id>
max_depth: 8
nodes:
  <노드 id>:                       # 질문 노드
    question: <질문 1개>
    method: rule 또는 model
    patterns: [<정규식>]            # method 가 rule 일 때만. 하나라도 맞으면 yes, 아니면 no
    branches: {<답>: <다음 노드 id>}  # rule 이면 키는 yes, no
    source_rule: <이 질문의 근거 규칙 출처(파일:줄 또는 규칙 이름)>
  <리프 id>:                       # 리프: 라벨
    label: <labels 안의 이름>
    template: "<서술 템플릿, {quote} 같은 슬롯만 사용>"
    slots: [quote]
"""

RULES = """\
설계 규칙:
- 루트에 가까울수록 일반적이고 근본적인 질문, 내려갈수록 세부로 갈라진다. 마지막 리프가 라벨이다.
- 한 노드의 자식들이 닿는 라벨 집합은 서로 겹치지 않게 나눈다.
- 모든 후보 이름은 어느 리프에든 닿아야 한다. 모든 노드는 시작 노드에서 도달할 수 있어야 한다. 순환은 없다.
- 질문 노드마다 source_rule 을 적는다(경계 규칙 원문에 근거가 있는 것만). 근거를 모르면 비워 둔다. 지어내지 않는다.
- 권장 조치가 타당한지는 묻지 않는다. 로그에서 확인되는 원인만 묻는다.
- 깊이(시작 노드에서 리프까지 노드 수)는 6 이하로 한다. 한 질문 노드의 분기는 2~4개다.
- 라벨을 하나씩 차례로 묻는 사슬("A 인가? 아니면 B 인가? 아니면 C 인가?") 구조를 만들지 않는다. 먼저 비슷한 라벨을 묶는 범주(예: 권한·인증, 네트워크, 빌드·코드, 환경·설정)를
  묻고, 범주 안에서 세부로 갈라 마지막에 리프(라벨)에 닿게 한다.
"""


def build_draft_prompt(labels: list[str], boundaries: str, definitions: dict[str, str] | None = None, extra: str = "") -> str:
    defs = "\n".join(f"- {k}: {v}" for k, v in (definitions or {}).items()) or "(정의 없음: 이름과 경계 규칙만으로 만든다)"
    return (f"CI 실패 로그의 원인을 분류하는 결정 트리를 만든다.\n\n후보 이름(라벨): {', '.join(labels)}\n\n라벨 한 줄 정의:\n{defs}\n\n"
            f"경계 규칙 원문:\n{boundaries.strip()}\n\n{RULES}\n{FORMAT_SPEC}\n{extra}".rstrip() + "\n")


def extract_yaml(text: str) -> str:
    m = re.search(r"```(?:ya?ml)?\s*\n(.*?)```", text, re.S)
    return (m.group(1) if m else text).strip() + "\n"


def generate(llm: LLM, model: str, labels: list[str], boundaries: str, definitions: dict[str, str] | None = None,
             max_attempts: int = 3) -> dict:
    """초안 YAML 을 만들고 `arg tree check` 를 통과할 때까지 최대 max_attempts 번 시도한다.
    반환: {tree, yaml, check, attempts, calls}. 끝내 실패하면 TreeError(마지막 검증 오류 포함)."""
    prompt = build_draft_prompt(labels, boundaries, definitions)
    last_err, last_yaml = "", ""
    for attempt in range(1, max_attempts + 1):
        retry = ""
        if last_err:
            retry = f"\n이전 시도의 검증 오류:\n{last_err}\n"
            if last_yaml:
                retry = f"\n이전 시도의 YAML:\n{last_yaml}\n이 YAML 을 고친다. 아래 오류만 고친 YAML 전체를 다시 출력한다.{retry}"
        text = llm(model, prompt + retry)
        last_yaml = extract_yaml(text)
        y = extract_yaml(text)
        try:
            tree = loads(y)
        except TreeError as e:
            last_err = f"- 읽기 오류: {e}"
            continue
        res = check(tree)
        if res["ok"]:
            return {"tree": tree, "yaml": y, "check": res, "attempts": attempt, "calls": attempt}
        last_err = "\n".join(f"- {e}" for e in res["errors"][:12])
    raise TreeError(f"초안이 {max_attempts}회 시도 뒤에도 구조 검증을 통과하지 못했다:\n{last_err}")


REVIEW_FORMAT = '답은 JSON 배열만: [{"node": "<노드 id 또는 null>", "kind": "missing|contradiction|overlap", "note": "<한 문장>"}]. 문제가 없으면 [].'


def build_review_prompt(tree_yaml: str, labels: list[str]) -> str:
    return ("아래 결정 트리를 검토한다. 누락(어느 후보 이름도 설명하지 못하는 경우), 모순(질문과 분기가 맞지 않음), 겹침(한 로그가 두 가지에 "
            "동시에 해당)만 지적한다. 고쳐 쓰지 않는다.\n\n"
            f"후보 이름: {', '.join(labels)}\n\n트리:\n{tree_yaml}\n\n{REVIEW_FORMAT}\n")


def parse_review(text: str) -> list[dict]:
    import json
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        return [{"node": None, "kind": "unparsed", "note": "교차 검토 응답을 읽지 못했다"}]
    try:
        items = json.loads(m.group(0))
    except ValueError:
        return [{"node": None, "kind": "unparsed", "note": "교차 검토 응답이 JSON 이 아니다"}]
    return [{"node": i.get("node"), "kind": str(i.get("kind", "")), "note": str(i.get("note", ""))[:300]} for i in items if isinstance(i, dict)]


def cross_review(llm: LLM, model: str, tree_yaml: str, labels: list[str]) -> list[dict]:
    """다른 계열 모델의 지적만 받는다(수정 안 함). 같은 제공사면 호출하는 쪽이 경고한다(5.2)."""
    return parse_review(llm(model, build_review_prompt(tree_yaml, labels)))


def draft_with_review(llm: LLM, main_model: str, review_model: str | None, labels: list[str], boundaries: str,
                      definitions: dict[str, str] | None = None) -> dict:
    out = generate(llm, main_model, labels, boundaries, definitions)
    out["review"] = cross_review(llm, review_model, out["yaml"], labels) if review_model else None
    out["calls"] += 1 if review_model else 0
    return out


def tree_hint(tree: Tree) -> str:
    """초안 요약(사람이 YAML 을 열기 전 훑어볼 한 줄)."""
    n_q = sum(1 for n in tree.nodes.values() if not n.is_leaf)
    return f"{tree.name}: 질문 {n_q}개, 리프 {len(tree.nodes) - n_q}개, 라벨 {len(tree.labels)}개, 깊이 상한 {tree.max_depth}"
