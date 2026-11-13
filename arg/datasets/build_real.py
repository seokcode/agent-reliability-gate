"""후보(LogChunks·GHA)에서 사람이 라벨링할 검토 시트와, 임시 라벨이 달린 케이스 파일을 만든다.

흐름(독립 라벨링을 지키기 위해 정답과 로그를 분리):
1. `sheet`  : 후보 중 규칙에 걸린 것을 라벨별로 골라 `real_review_sheet.jsonl`(로그만, 정답 없음)을 만든다.
              은총·동석이 이 파일만 보고 각자 라벨을 매긴다.
2. `cases`  : 임시 라벨(Claude 판단, `labels_provisional.json`)을 합쳐 평가용 케이스 파일을 만든다.
              각 행에 `label_status: provisional-claude`가 붙는다. 사람 라벨이 모이면 `agreement`로 일치도를 본다.
3. `agreement`: 두 사람 이상의 라벨 파일에서 일치율과 Cohen's kappa를 계산한다.

라벨 값은 9종(`unsupported` 포함, #207) + `other`(9종에 해당하지 않음). `other`를 쓸지 말지는 팀 결정 사항이며,
여기서는 "결정 전까지 other로 표시된 케이스는 평가에서 제외"하는 쪽으로 구현한다.
"""
from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from pathlib import Path

LABELS = [
    "dependency_conflict", "compile_error", "test_failure", "image_pull_error",
    "oom_killed", "missing_secret_or_config", "network_timeout", "permission_denied",
    "unsupported",          # 정식 라벨(#207): 버전·이미지·플랫폼·형식 자체를 버렸거나 지원 종료, 더 이상 유효로 다루지 않음
    "build_error", "not_found", "rate_exceeded", "other",   # 추가 라벨(#202)
]


def read_jsonl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def cohen_kappa(a: list[str], b: list[str]) -> float:
    n = len(a)
    if n == 0:
        return float("nan")
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum((ca[k] / n) * (cb[k] / n) for k in set(ca) | set(cb))
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def cmd_sheet(a: argparse.Namespace) -> None:
    rows = []
    for p in a.candidates:
        rows += read_jsonl(Path(p))
    rng = random.Random(a.seed)
    chosen: dict[str, dict] = {}
    for label in LABELS:
        pool = [r for r in rows if label in r.get("candidates", []) and r["source_id"] not in chosen]
        rng.shuffle(pool)
        for r in pool[: a.per_label]:
            chosen[r["source_id"]] = {**r, "rule_hint": label}
    ids = sorted(chosen)
    rng.shuffle(ids)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    # 시트에는 로그만(규칙 힌트·정답 없음). 힌트는 별도 파일에 둔다(라벨러에게 보이지 않게).
    with out.open("w", encoding="utf-8") as f:
        for i, sid in enumerate(ids, 1):
            r = chosen[sid]
            f.write(json.dumps({"id": f"real_{i:03d}", "source_id": sid, "evidence": r["evidence"]}, ensure_ascii=False) + "\n")
    hints = {f"real_{i:03d}": {"source_id": sid, "rule_hint": chosen[sid]["rule_hint"], "source": chosen[sid]["source"],
                                "license": chosen[sid]["license"], "repo": chosen[sid].get("repo")} for i, sid in enumerate(ids, 1)}
    Path(a.hints).write_text(json.dumps(hints, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"sheet: {len(ids)} cases -> {out}")


def cmd_cases(a: argparse.Namespace) -> None:
    sheet = {r["id"]: r for r in read_jsonl(Path(a.sheet))}
    labels = json.loads(Path(a.labels).read_text(encoding="utf-8"))
    hints = json.loads(Path(a.hints).read_text(encoding="utf-8"))
    out = Path(a.out)
    n = 0
    skipped = Counter()
    with out.open("w", encoding="utf-8") as f:
        for cid, r in sheet.items():
            lab = labels.get(cid)
            if lab not in LABELS and not (a.include_other and lab == "other"):
                skipped[lab or "unlabeled"] += 1
                continue
            h = hints[cid]
            f.write(json.dumps({
                "id": f"{lab}_{cid}", "case_id": cid, "category": lab, "expected_root_cause": lab,
                "evidence": r["evidence"], "source": h["source"], "source_id": h["source_id"], "license": h["license"],
                "label_status": a.status, "ambiguous": False, "environment_sensitive": False,
            }, ensure_ascii=False) + "\n")
            n += 1
    print(f"cases: {n} written, skipped {dict(skipped)}")


def cmd_agreement(a: argparse.Namespace) -> None:
    A = json.loads(Path(a.a).read_text(encoding="utf-8"))
    B = json.loads(Path(a.b).read_text(encoding="utf-8"))
    ids = sorted(set(A) & set(B))
    x, y = [A[i] for i in ids], [B[i] for i in ids]
    agree = sum(p == q for p, q in zip(x, y))
    print(f"n={len(ids)} agree={agree} ({agree / max(len(ids), 1):.1%}) kappa={cohen_kappa(x, y):.3f}")
    for i in ids:
        if A[i] != B[i]:
            print(f"  {i}: {A[i]} vs {B[i]}")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sheet")
    s.add_argument("--candidates", nargs="+", required=True)
    s.add_argument("--per-label", type=int, default=6)
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--out", required=True)
    s.add_argument("--hints", required=True)
    s.set_defaults(fn=cmd_sheet)
    c = sub.add_parser("cases")
    c.add_argument("--sheet", required=True)
    c.add_argument("--labels", required=True)
    c.add_argument("--hints", required=True)
    c.add_argument("--status", default="provisional-claude")
    c.add_argument("--include-other", action="store_true")
    c.add_argument("--out", required=True)
    c.set_defaults(fn=cmd_cases)
    g = sub.add_parser("agreement")
    g.add_argument("a")
    g.add_argument("b")
    g.set_defaults(fn=cmd_agreement)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
