"""`arg tree ...` 명령: check · summary · approve · draft.

- `check`   구조 검증(모델 호출 없음). 오류가 있으면 종료 코드 1. 승인 상태 경고를 함께 보여 준다.
- `summary` 케이스 파일에 규칙 노드만 돌려 도달 건수·other 비율·도달 0건 노드를 본다(모델 호출 없음). 수정용 분할 파일을 넘기는 것을 권한다.
- `approve` 트리 지문·승인자·시각을 `<트리>.approval.json` 에 기록한다.
- `draft`   LLM 초안 생성(+교차 검토). **기본은 계획만 출력**하고 `--yes` 를 줘야 호출한다(호출 수와 비용 승인). 호출 전 모델 사전 검증을 거친다.
"""
from __future__ import annotations

import json
import pathlib
import sys

from . import approve as _approve
from . import check as _check
from . import draft as _draft
from . import report as _report
from . import schema as _schema
from . import walk as _walk


def _load(path):
    try:
        return _schema.load(path)
    except (_schema.TreeError, OSError) as e:
        print(f"arg tree: {e}", file=sys.stderr)
        return None


def cmd_check(a) -> int:
    tree = _load(a.tree)
    if tree is None:
        return 2
    res = _check.check(tree)
    st = _approve.status(tree, a.tree)
    if a.json:
        print(json.dumps({**res, "tree_digest": _schema.digest(tree), "label_set_digest": _schema.label_set_digest(tree.labels), "approval": st},
                         ensure_ascii=False, indent=2))
    else:
        print(f"트리 `{tree.name}` 지문 {_schema.digest(tree)}, 후보 이름 {len(tree.labels)}개, 노드 {len(tree.nodes)}개, 깊이 {res['depth']}")
        for e in res["errors"]:
            print(f"오류: {e}")
        for w in res["warnings"]:
            print(f"경고: {w}")
        if st["warning"]:
            print(f"경고: {st['warning']}")
        print("검증 통과" if res["ok"] else f"검증 실패({len(res['errors'])}건)")
    return 0 if res["ok"] else 1


def _read_cases(path) -> list[dict]:
    return [json.loads(x) for x in pathlib.Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]


def cmd_summary(a) -> int:
    tree = _load(a.tree)
    if tree is None:
        return 2
    res = _check.check(tree)
    if not res["ok"]:
        print("arg tree: 구조 검증을 먼저 통과해야 한다(`arg tree check`)", file=sys.stderr)
        return 1
    rows = _read_cases(a.cases)
    results, gold = [], {}
    for r in rows:
        log = r.get("evidence") or r.get("log") or ""
        w = _walk.walk(tree, log, model_answer=None)
        results.append({"id": r["id"], "label": w["label"], "path": w["path"], "status": w["status"]})
        if r.get("expected_root_cause"):
            gold[r["id"]] = r["expected_root_cause"]
    s = _report.summarize(tree, results, split=a.split, gold=gold or None)
    if a.json:
        print(json.dumps({k: v for k, v in s.items() if k != "usage"} | {"usage": s["usage"]}, ensure_ascii=False, indent=2))
    else:
        print(_report.render(s))
        print("(모델 노드는 호출하지 않아 규칙 노드까지만 통과한다. 라벨 없음은 모델 노드에서 멈춘 건수다)")
    return 0


def cmd_approve(a) -> int:
    tree = _load(a.tree)
    if tree is None:
        return 2
    res = _check.check(tree)
    if not res["ok"]:
        print("arg tree: 구조 검증을 통과하지 못한 트리는 승인할 수 없다", file=sys.stderr)
        return 1
    try:
        rec = _approve.approve(a.tree, a.by)
    except ValueError as e:
        print(f"arg tree: {e}", file=sys.stderr)
        return 2
    print(f"승인 기록: {rec['tree_digest']} / {rec['approver']} / {rec['approved_at']}")
    return 0


def cmd_draft(a) -> int:
    from .. import common as ac
    from .. import labels as L
    labels = [x.strip() for x in a.labels.split(",") if x.strip()] if a.labels else list(L.ALL)
    if a.review_model in ("none", ""):
        a.review_model = None
    bounds = pathlib.Path(a.boundaries).read_text(encoding="utf-8") if a.boundaries else "\n".join(f"- {b}" for b in L.BOUNDARIES)
    defs = {k: v for k, v in L.DEFINITIONS.items() if k in labels}
    calls = 1 + (1 if a.review_model else 0)
    print(f"초안 생성: 모델 {a.model}" + (f", 교차 검토 {a.review_model}" if a.review_model else "") +
          f", 후보 이름 {len(labels)}개. 예상 호출 {calls}~{calls + 1}회(검증 실패 시 재시도 1회)")
    if not a.yes:
        print("계획만 출력했다. 호출하려면 --yes 를 붙인다(호출 비용 승인).")
        return 0
    from .. import judges, preflight
    if preflight.enabled():
        try:
            preflight.ensure({"tree_draft": a.model, "tree_review": a.review_model})
        except preflight.PreflightError as e:
            print(f"arg tree: {e}", file=sys.stderr)
            return 2
    if a.review_model and judges.same_provider(a.model, a.review_model):
        print("경고: 초안 모델과 교차 검토 모델이 같은 제공사다(독립성이 약하다).", file=sys.stderr)

    def llm(model, prompt):
        return ac.call_llm(model, prompt, temperature=0.0, max_tokens=a.max_tokens)["text"]
    try:
        out = _draft.draft_with_review(llm, a.model, a.review_model, labels, bounds, defs)
    except _schema.TreeError as e:
        print(f"arg tree: {e}", file=sys.stderr)
        return 1
    pathlib.Path(a.out).write_text(out["yaml"], encoding="utf-8")
    print(f"초안을 썼다: {a.out} ({_draft.tree_hint(out['tree'])}, 호출 {out['calls']}회). 승인 전까지 초안이다. YAML 을 직접 고친 뒤 `arg tree check` 를 다시 실행한다.")
    if out["review"]:
        for r in out["review"]:
            print(f"교차 검토 지적[{r['kind']}] {r['node'] or '-'}: {r['note']}")
    return 0


def cmd_review(a) -> int:
    """이미 있는 트리 YAML 을 다른 모델이 검토한다(지적만, 고치지 않는다). 초안 모델과 검토 모델의 제공사(게이트웨이)가 다를 때 따로 실행하는 용도다."""
    from .. import common as ac
    tree = _load(a.tree)
    if tree is None:
        return 2
    print(f"교차 검토: 모델 {a.model}, 호출 1회. " + ("" if a.yes else "계획만 출력했다. --yes 를 붙이면 호출한다."))
    if not a.yes:
        return 0
    from .. import preflight
    if preflight.enabled():
        try:
            preflight.ensure({"tree_review": a.model})
        except preflight.PreflightError as e:
            print(f"arg tree: {e}", file=sys.stderr)
            return 2
    text = pathlib.Path(a.tree).read_text(encoding="utf-8")
    items = _draft.cross_review(lambda m, p: ac.call_llm(m, p, temperature=0.0, max_tokens=a.max_tokens)["text"], a.model, text, tree.labels)
    if a.out:
        pathlib.Path(a.out).write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"지적 {len(items)}건")
    for r in items:
        print(f"[{r['kind']}] {r['node'] or '-'}: {r['note']}")
    return 0


def add_parser(sub) -> None:
    t = sub.add_parser("tree", help="결정 트리: 구조 검증·시험 요약·승인·초안 생성")
    ts = t.add_subparsers(dest="tree_cmd", required=True)
    p = ts.add_parser("check", help="구조 검증(모델 호출 없음). 오류가 있으면 종료 코드 1")
    p.add_argument("tree"); p.add_argument("--json", action="store_true"); p.set_defaults(fn=cmd_check)
    p = ts.add_parser("summary", help="케이스 파일로 시험 요약(규칙 노드까지, 모델 호출 없음)")
    p.add_argument("tree"); p.add_argument("--cases", required=True)
    p.add_argument("--split", choices=["fix", "validation"], help="이 케이스 파일이 수정용인지 검증용인지(점수 주장은 검증용만)")
    p.add_argument("--json", action="store_true"); p.set_defaults(fn=cmd_summary)
    p = ts.add_parser("approve", help="트리 지문·승인자·시각을 기록")
    p.add_argument("tree"); p.add_argument("--by", required=True, help="승인자 이름"); p.set_defaults(fn=cmd_approve)
    p = ts.add_parser("draft", help="LLM 초안 생성(+교차 검토). 기본은 계획만 출력, --yes 를 줘야 호출")
    p.add_argument("--out", required=True); p.add_argument("--labels", help="후보 이름(쉼표). 없으면 현재 라벨 체계 전체")
    p.add_argument("--boundaries", help="경계 규칙 파일. 없으면 arg/labels.py 의 BOUNDARIES")
    p.add_argument("--model", default="solar-pro4"); p.add_argument("--review-model", default="gpt-6-luna")
    p.add_argument("--max-tokens", type=int, default=3000); p.add_argument("--yes", action="store_true", help="호출 비용을 승인하고 실행")
    p.set_defaults(fn=cmd_draft)
    p = ts.add_parser("review", help="트리 YAML 을 다른 모델이 검토(지적만). 기본은 계획만 출력, --yes 를 줘야 호출")
    p.add_argument("tree"); p.add_argument("--model", default="gpt-6-luna"); p.add_argument("--max-tokens", type=int, default=2000)
    p.add_argument("--out"); p.add_argument("--yes", action="store_true"); p.set_defaults(fn=cmd_review)
