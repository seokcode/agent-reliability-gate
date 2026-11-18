"""`arg refs ...`: 기준 답을 만들고 점수화하고 사람 질문을 고른다(계획서 6.2, 5.3). 이미 있는 `arg run` 결과 파일을 입력으로 쓰므로 모델 호출이 없다.

- `build`  케이스 + 메인 결과(+교차 결과, 트리, 사용자 라벨)로 기준 답 파일을 만든다. 사용자 라벨은 우선한다(status human, source user_label).
- `score`  기준 답으로 한 실행(base 또는 head)의 strict/lenient 정확도를 계산한다. pending 은 분모에서 뺀다.
- `queue`  base·head 결과와 기준 답으로 사람에게 물을 질문을 고른다(영향 기반, 최악·최선 범위, 묶기, 재사용, 상한, 검토용 표본).
- `apply`  사람 답을 기준 답에 반영한다(status human, source human_review).
"""
from __future__ import annotations

import json
import pathlib
import sys
from collections import Counter

from . import human_queue as hq
from . import refanswer as ra
from . import tiers


def _rj(p):
    return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))


def _wj(p, obj):
    pathlib.Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def predictions(doc: dict) -> dict[str, dict]:
    """`arg run` 결과 JSON -> {case_id: {label, evidence_score, format_error}}. 반복이 여럿이면 최빈 라벨(동수면 사전순 앞)을 쓰고 근거 점수는 평균."""
    by: dict[str, list] = {}
    for c in doc["cases"]:
        by.setdefault(c["case_id"], []).append(c)
    out = {}
    for cid, cs in by.items():
        labels = [c.get("prediction") for c in cs if c.get("prediction")]
        label = sorted(Counter(labels).items(), key=lambda kv: (-kv[1], kv[0]))[0][0] if labels else None
        ev = [m["value"] for c in cs for m in c.get("metrics", []) if m.get("name") == "evidence" and m.get("value") is not None]
        out[cid] = {"label": label, "evidence_score": (sum(ev) / len(ev)) if ev else None, "format_error": label is None}
    return out


def build(cases: list[dict], main: dict, cross: dict | None = None, tree=None, user_labels: dict | None = None,
          cfg: tiers.TierConfig | None = None) -> list[dict]:
    from .tree import digest, label_set_digest
    td = digest(tree) if tree is not None else None
    lsd = label_set_digest(tree.labels) if tree is not None else None
    refs = []
    for c in cases:
        cid = c["id"]
        log = c.get("evidence") or c.get("log") or ""
        if user_labels and cid in user_labels:
            refs.append(ra.from_user_label(cid, log, user_labels[cid], tree, td, lsd))
            continue
        m = main.get(cid) or {"label": None, "format_error": True}
        x = (cross or {}).get(cid)
        r = tiers.decide(cid, main=m, cross=x, cfg=cfg, tree=tree)
        # 교차 결과가 필요한데 아직 없으면 pending(사람이 아니라 교차가 먼저 필요함)이고, 메인 라벨은 잠정으로 둔다
        status = r.status
        near = []
        if tree is not None and r.label:
            from .tree.walk import nearest
            near = nearest(tree, r.label)
        refs.append(ra.make(cid, log, r.label, status, "model", near, None, td, lsd))
    return refs


def cmd_build(a) -> int:
    cases = [json.loads(x) for x in pathlib.Path(a.cases).read_text(encoding="utf-8").splitlines() if x.strip()]
    tree = None
    if a.tree:
        from .tree import load
        tree = load(a.tree)
    refs = build(cases, predictions(_rj(a.main)), predictions(_rj(a.cross)) if a.cross else None, tree,
                 _rj(a.user_labels) if a.user_labels else None)
    _wj(a.out, refs)
    d = ra.distribution(refs)
    print(f"기준 답 {d['total']}건: " + ", ".join(f"{k} {v}" for k, v in d["by_status"].items()) + " | " +
          ", ".join(f"{k} {v}" for k, v in d["by_source"].items()))
    if d["pending"]:
        print(f"미확정 {d['pending']}건은 점수에서 제외된다(교차 결과가 필요하거나 라벨을 읽지 못함)")
    return 0


def cmd_score(a) -> int:
    refs = _rj(a.refs)
    preds = {k: v["label"] for k, v in predictions(_rj(a.run)).items()}
    s = ra.scored_accuracy(refs, preds)
    if a.json:
        print(json.dumps(s, ensure_ascii=False))
    else:
        print(f"strict {s['strict']:.1%}, lenient {s['lenient']:.1%} (채점 {s['n']}건, 제외 {s['excluded']}건)" if s["n"] else "채점할 건이 없다")
    return 0


def cmd_queue(a) -> int:
    refs = {r["case_id"]: r for r in _rj(a.refs)}
    base, head = predictions(_rj(a.base)), predictions(_rj(a.head))
    items = [{**r, "base_label": (base.get(cid) or {}).get("label"), "head_label": (head.get(cid) or {}).get("label")} for cid, r in refs.items()]
    store = hq.HumanStore(a.store) if a.store else None
    rng = hq.delta_range(items)
    if a.max_drop_pp is not None and not hq.range_needs_human(items, a.max_drop_pp):
        sel = {"ask": [], "reused": [], "skipped_no_impact": [], "deferred": [], "cap": a.cap, "groups": 0}
        why = "미확정이 결정을 바꾸지 않는다(최악·최선 범위가 허용 하락의 같은 쪽)"
    else:
        sel = hq.select_questions(items, cap=a.cap, store=store)
        why = None
    out = {"range": rng, "questions": sel, "sample": hq.review_sample(items, a.sample, a.seed), "no_question_reason": why}
    if a.out:
        _wj(a.out, out)
    print(f"질문 {len(sel['ask'])}건(상한 {a.cap}), 재사용 {len(sel['reused'])}건, 영향 없어 생략 {len(sel['skipped_no_impact'])}건, 상한 초과 pending {len(sel['deferred'])}건")
    if rng["worst_pp"] is not None:
        print(f"head-base 정확도 차이 범위: {rng['worst_pp']:+.1f}%p ~ {rng['best_pp']:+.1f}%p (영향 있는 미확정 {rng['undecided_with_impact']}건)")
    if why:
        print(f"질문하지 않음: {why}")
    return 0


def cmd_apply(a) -> int:
    refs = hq.apply_answers(_rj(a.refs), _rj(a.answers))
    _wj(a.out or a.refs, refs)
    print(f"사람 답 {len(_rj(a.answers))}건을 반영했다. 점수는 `arg refs score` 로 다시 계산한다.")
    return 0


def add_parser(sub) -> None:
    r = sub.add_parser("refs", help="기준 답: 만들기·점수·사람 질문 선별·사람 답 반영(모델 호출 없음)")
    rs = r.add_subparsers(dest="refs_cmd", required=True)
    p = rs.add_parser("build", help="케이스 + 메인(+교차) 실행 결과로 기준 답 파일 생성")
    p.add_argument("--cases", required=True); p.add_argument("--main", required=True, help="메인 모델의 arg run 결과 JSON")
    p.add_argument("--cross", help="교차 모델의 arg run 결과 JSON"); p.add_argument("--tree"); p.add_argument("--user-labels", help="{case_id: 라벨} JSON")
    p.add_argument("--out", required=True); p.set_defaults(fn=cmd_build)
    p = rs.add_parser("score", help="기준 답으로 한 실행의 strict/lenient 정확도")
    p.add_argument("--refs", required=True); p.add_argument("--run", required=True); p.add_argument("--json", action="store_true"); p.set_defaults(fn=cmd_score)
    p = rs.add_parser("queue", help="사람에게 물을 질문 선별(영향 기반·범위·묶기·재사용·상한)")
    p.add_argument("--refs", required=True); p.add_argument("--base", required=True); p.add_argument("--head", required=True)
    p.add_argument("--cap", type=int, default=hq.DEFAULT_CAP, help="실행당 질문 상한(D-2 임시 기본값)")
    p.add_argument("--sample", type=int, default=hq.DEFAULT_SAMPLE_N, help="검토용 표본 건수(D-7 임시 기본값)"); p.add_argument("--seed", type=int, default=0)
    p.add_argument("--max-drop-pp", type=float, help="허용 하락(%%p). 주면 범위가 임계값에 걸칠 때만 묻는다")
    p.add_argument("--store", help="사람 답 저장 파일(재사용)"); p.add_argument("--out"); p.set_defaults(fn=cmd_queue)
    p = rs.add_parser("apply", help="사람 답({case_id: 라벨} JSON)을 기준 답에 반영")
    p.add_argument("--refs", required=True); p.add_argument("--answers", required=True); p.add_argument("--out"); p.set_defaults(fn=cmd_apply)
