"""트리 방식 vs 한 번 호출 방식 비교(계획서 P1-0, 11절). 같은 케이스·같은 모델·같은 정답으로 정확도, 호출 수, 토큰, 무효 답 비율을 잰다.

모델 호출이 든다. 키는 환경 변수(ARG_GATEWAY_URL, ARG_GATEWAY_KEY)로만 받고 출력하지 않는다. `--yes` 가 없으면 호출 계획(건수)만 출력한다.
정답은 사람이 확정한 라벨이 아니라 파일의 `expected_root_cause`(잠정 라벨일 수 있음)다. 결과 요약에 이 한계를 적는다.
원문 케이스는 저장소에 넣지 않는다(결과에는 케이스 id 와 라벨만 남긴다).
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import math
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from arg import common as ac  # noqa: E402
from arg import labels as L  # noqa: E402
from arg import tiers  # noqa: E402
from arg.github_app.classify import classify_prompt  # noqa: E402
from arg.tree import load  # noqa: E402
from arg.tree.walk import nearest, walk  # noqa: E402


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (c - h, c + h)


def node_prompt(node, log: str) -> str:
    opts = "\n".join(f"- {k}" for k in node.branches)
    return (f"CI 실패 로그를 읽고 아래 질문에 답한다.\n\n질문: {node.question}\n답 후보:\n{opts}\n\n"
            '출력은 JSON 한 줄만: {"answer": "<답 후보 중 하나>", "quote": "<근거가 되는 로그 원문 한 줄(로그에 있는 그대로)>"}\n\n'
            f"로그:\n{log}\n")


def parse_answer(text: str) -> tuple[str, str]:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return "", ""
    try:
        d = json.loads(m.group(0))
        return str(d.get("answer", "")).strip(), str(d.get("quote", "")).strip()
    except ValueError:
        return "", ""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cases", required=True); ap.add_argument("--tree", default=str(ROOT / "trees" / "ci-failure-14.yaml"))
    ap.add_argument("--model", default="solar-pro4"); ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--limit", type=int, default=0); ap.add_argument("--out", required=True)
    ap.add_argument("--max-input-chars", type=int, default=30000); ap.add_argument("--yes", action="store_true")
    ap.add_argument("--reuse-single", help="이전 결과 JSON 의 한 번 호출 라벨을 다시 쓴다(한 번 호출은 다시 부르지 않는다)")
    ap.add_argument("--hidden-frac", type=float, default=0.5); ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    cases = [json.loads(x) for x in pathlib.Path(a.cases).read_text(encoding="utf-8").splitlines() if x.strip()]
    if a.limit:
        cases = cases[:a.limit]
    tree = load(a.tree)
    n_model_nodes = 2
    print(f"케이스 {len(cases)}건, 모델 {a.model}: 한 번 호출 {len(cases)}회 + 트리 최대 {len(cases) * n_model_nodes}회(규칙 노드는 호출 없음)")
    if not a.yes:
        print("계획만 출력했다. 호출하려면 --yes")
        return 0
    labels = list(L.ALL)
    usage = {"single": {"calls": 0, "pt": 0, "ct": 0}, "tree": {"calls": 0, "pt": 0, "ct": 0}}

    def single(c):
        log = ac.cap_input(c["evidence"], a.max_input_chars)[0]
        r = ac.call_llm(a.model, classify_prompt(log), temperature=0.0, max_tokens=300)
        lab, _, mode = ac.parse_label_ex(r["text"], labels)
        return c["id"], (lab if lab in labels else None), r

    def tree_one(c):
        log = ac.cap_input(c["evidence"], a.max_input_chars)[0]
        used = []

        def model_answer(node, text):
            r = ac.call_llm(a.model, node_prompt(node, text), temperature=0.0, max_tokens=200)
            used.append(r)
            return parse_answer(r["text"])
        w = walk(tree, log, model_answer)
        return c["id"], w, used

    prev = {}
    if a.reuse_single:
        prev = {r["id"]: r["single"] for r in json.loads(pathlib.Path(a.reuse_single).read_text(encoding="utf-8"))["per_case"]}
    with cf.ThreadPoolExecutor(a.workers) as ex:
        s_res = [(c["id"], prev.get(c["id"]), {"prompt_tokens": 0, "completion_tokens": 0}) for c in cases] if prev else list(ex.map(single, cases))
        t_res = list(ex.map(tree_one, cases))
    for _, _, r in ([] if prev else s_res):
        usage["single"]["calls"] += 1; usage["single"]["pt"] += r["prompt_tokens"]; usage["single"]["ct"] += r["completion_tokens"]
    for _, _, used in t_res:
        for r in used:
            usage["tree"]["calls"] += 1; usage["tree"]["pt"] += r["prompt_tokens"]; usage["tree"]["ct"] += r["completion_tokens"]
    gold = {c["id"]: c["expected_root_cause"] for c in cases}
    s_lab = {i: lab for i, lab, _ in s_res}
    t_lab = {i: w["label"] for i, w, _ in t_res}
    t_status = {}
    for _, w, _ in t_res:
        t_status[w["status"]] = t_status.get(w["status"], 0) + 1
    n = len(cases)
    from arg.splitting import bucket
    hidden = {c["id"] for c in cases if bucket(c["id"], a.seed) < a.hidden_frac}
    halves = {}
    for name, ids in (("fix", [c["id"] for c in cases if c["id"] not in hidden]), ("validation", sorted(hidden))):
        m = len(ids)
        ks_h = sum(1 for i in ids if s_lab.get(i) == gold[i]); kt_h = sum(1 for i in ids if t_lab.get(i) == gold[i])
        halves[name] = {"cases": m, "single": ks_h / m if m else None, "tree": kt_h / m if m else None,
                        "single_wilson95": wilson(ks_h, m), "tree_wilson95": wilson(kt_h, m)}

    def acc(pred, lenient=False):
        k = 0
        for i, g in gold.items():
            p = pred.get(i)
            k += (p == g) or (lenient and p is not None and p in nearest(tree, g))
        return k
    ks, kt = acc(s_lab), acc(t_lab)
    both = sum(1 for i in gold if s_lab.get(i) == gold[i] and t_lab.get(i) == gold[i])
    only_s = sum(1 for i in gold if s_lab.get(i) == gold[i] and t_lab.get(i) != gold[i])
    only_t = sum(1 for i in gold if t_lab.get(i) == gold[i] and s_lab.get(i) != gold[i])
    # 단계 판정 교차 호출 비율(한 번 호출 결과 기준, 추가 호출 없음)
    ms = [tiers.decide(i, main={"label": lab, "format_error": lab is None}) for i, lab, _ in s_res]
    rate = tiers.cross_call_rate(ms)
    out = {"model": a.model, "cases": n, "gold_note": "정답은 파일의 expected_root_cause(잠정 라벨일 수 있음), 사람 확정 아님. 실행 1회라 반복 변동은 포함하지 않았다.",
           "single": {"correct": ks, "accuracy": ks / n, "wilson95": wilson(ks, n), "none": sum(1 for v in s_lab.values() if v is None), **usage["single"]},
           "tree": {"correct": kt, "accuracy": kt / n, "wilson95": wilson(kt, n), "status": t_status,
                    "lenient_correct": acc(t_lab, True), **usage["tree"]},
           "split": halves, "reused_single": bool(prev),
           "paired": {"both_correct": both, "single_only": only_s, "tree_only": only_t},
           "cross_call_rate_from_single": rate,
           "per_case": [{"id": i, "gold": gold[i], "single": s_lab.get(i), "tree": t_lab.get(i), "tree_status": w["status"]} for i, w, _ in t_res]}
    pathlib.Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"한 번 호출 {ks}/{n} = {ks / n:.1%} {tuple(round(x, 3) for x in wilson(ks, n))}, 호출 {usage['single']['calls']}, 토큰 {usage['single']['pt'] + usage['single']['ct']}")
    print(f"트리      {kt}/{n} = {kt / n:.1%} {tuple(round(x, 3) for x in wilson(kt, n))}, 호출 {usage['tree']['calls']}, 토큰 {usage['tree']['pt'] + usage['tree']['ct']}, 상태 {t_status}")
    for name, h in halves.items():
        print(f"[{name} {h['cases']}건] 한 번 호출 {h['single']:.1%}, 트리 {h['tree']:.1%}  (수정용 분할로 고치고 점수 주장은 검증용 분할만)")
    print(f"쌍 비교: 둘 다 맞음 {both}, 한 번 호출만 맞음 {only_s}, 트리만 맞음 {only_t}")
    print(f"교차 호출 필요 비율(한 번 호출 기준): {rate['cross_rate']:.1%} {rate['by_condition']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
