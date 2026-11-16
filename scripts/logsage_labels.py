"""LogSage 94건 라벨링·평가 도구(#174). 원문이 든 모든 중간 산출물은 data/external/ (git 제외)에만 둔다.

단계:  prompts -> solar / claude(라벨러 두 곳) -> agree -> pack(불일치 모음) -> finalize(라벨 파일) -> eval-cases -> (arg run) -> score
라벨러 두 곳은 서로의 답을 보지 못한다. solar-pro4 는 평가 대상이라 라벨러로 쓰지 않는다(두 번째 라벨러는 syn-pro: 계획의 solar-pro3 는 Upstage 가 폐기해 호출 불가).
키는 .env 의 upstage_api_keys 첫 값을 환경변수로만 전달하고 출력·저장하지 않는다.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from arg import common as ac  # noqa: E402
from arg.datasets import labels as L  # noqa: E402
from arg.datasets import logsage_labels as LL  # noqa: E402

EXT = ROOT / "data" / "external"
RAW = EXT / "logsage_raw_cases.jsonl"
WORK = EXT / "logsage_labeling"
SOLAR_LABELER = "syn-pro"       # solar-pro3 was deprecated by Upstage (HTTP 400, 2026-11); syn-pro is not the measured model
CLAUDE_SETTINGS = os.path.expanduser("~/.claude/settings-bedrock.json")
BATCH_CHARS = 36000

RULES = """You are labeling the ROOT CAUSE of failed GitHub Actions jobs. For each case choose exactly ONE label from the closed set below.
Work independently, use only the log text of each case, and do not use any other source. Choose `other` when the cause is visible but fits no label.

## Labels
{taxonomy}

## Boundary rules
{boundaries}

## Decision order (apply top to bottom, first match wins)
1. Ignore wrapper lines (`Process completed with exit code N`, `Task failed`, `Execution failed for task`, `make: *** Error N`, npm ELIFECYCLE) and warnings (`##[warning]`, deprecation notices). They are not the cause.
2. If the remaining lines converge on ONE cause that fits a specific label, use that label. Follow-on errors of a first error and repeats of the same cause count as one. If errors and warnings both appear, errors win.
3. If no specific label fits but a tool, policy check or plain text EXPLAINS what failed (lint/format findings, allow-list violation, vulnerability count, cancellation, CI platform failure), use `other`. Several findings from one tool are still `other`.
4. If several unrelated errors appear without explanation and the log cannot tell which one caused the failure, use `unspecified_failure`.
5. If nothing but wrapper lines and uninformative output (command echo, env block, help text, passed lines) remains, use `unspecified_failure`. Never guess `permission_denied` or `missing_secret_or_config` without a line that shows it.
"""

REPLY = """## Reply format
Reply with ONLY JSON objects, one per line, no prose, no code fences, one object per case:
{"id": "<case id>", "label": "<label>", "reason": "<one short sentence in your own words, no quoted log lines>"}
"""


def rules_text() -> str:
    tax = "\n".join(f"- {k}: {v}" for k, v in L.TAXONOMY.items())
    bnd = "\n".join(f"- {s} -> {lab}" for s, lab, _ in L.BOUNDARIES)
    return RULES.format(taxonomy=tax, boundaries=bnd) + "\n" + REPLY


def load_raw() -> list[dict]:
    return [json.loads(x) for x in RAW.read_text(encoding="utf-8").splitlines() if x.strip()]


def capped(c: dict) -> str:
    return ac.cap_input(c["log"], ac.DEFAULT_MAX_INPUT_CHARS)[0]


def case_block(c: dict) -> str:
    return f'=== CASE id={c["id"]} ===\n{capped(c)}\n=== END CASE ==='


def batches(cases: list[dict]) -> list[list[dict]]:
    out, cur, size = [], [], 0
    for c in cases:
        n = len(capped(c))
        if cur and size + n > BATCH_CHARS:
            out.append(cur)
            cur, size = [], 0
        cur.append(c)
        size += n
    return out + ([cur] if cur else [])


def batch_prompt(batch: list[dict]) -> str:
    return rules_text() + "\n## Cases\n" + "\n\n".join(case_block(c) for c in batch) + "\n\nNow output one JSON line per case (" + str(len(batch)) + " lines).\n"


def cmd_prompts(_a) -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    bs = batches(load_raw())
    for n, b in enumerate(bs):
        (WORK / f"batch_{n:02d}.txt").write_text(batch_prompt(b), encoding="utf-8")
        (WORK / f"batch_{n:02d}.ids.json").write_text(json.dumps([c["id"] for c in b]), encoding="utf-8")
    print(f"{len(bs)} batches in {WORK}")


def _batch_ids(n: int) -> list[str]:
    return json.loads((WORK / f"batch_{n:02d}.ids.json").read_text(encoding="utf-8"))


def _n_batches() -> int:
    return len(list(WORK.glob("batch_*.ids.json")))


def cmd_claude(a) -> None:
    """배치마다 claude -p 를 병렬로 돌린다(Read 만 허용, 쓰기·실행 도구 차단). 출력은 batch_NN.claude.txt."""
    def run(n: int) -> tuple[int, int]:
        out = WORK / f"batch_{n:02d}.claude.txt"
        if out.exists() and not a.force:
            return n, 0
        prompt = (WORK / f"batch_{n:02d}.txt").read_text(encoding="utf-8")
        p = subprocess.run(["claude", "--settings", CLAUDE_SETTINGS, "-p", "--allowedTools", "Read",
                            "--disallowedTools", "Write", "Edit", "Bash"], input=prompt, capture_output=True, text=True, timeout=1500)
        out.write_text(p.stdout, encoding="utf-8")
        return n, p.returncode
    with cf.ThreadPoolExecutor(max_workers=a.workers) as ex:
        for n, rc in ex.map(run, range(_n_batches())):
            print(f"batch {n:02d} rc={rc}", flush=True)


def _upstage_key() -> str:
    for ln in (ROOT.parents[0] / "agent-reliability-gate" / ".env").read_text(encoding="utf-8").splitlines():
        if ln.startswith("upstage_api_keys"):
            return ln.split("=", 1)[1].strip().strip("\"'").split(",")[0].strip()
    raise SystemExit("upstage_api_keys 없음")


def cmd_solar(a) -> None:
    """케이스당 1회 호출(두 번째 라벨러). 결과는 solar_votes.json 과 solar_usage.json(파일 이름은 예전 계획 그대로)."""
    os.environ["ARG_GATEWAY_URL"] = "https://api.upstage.ai"
    os.environ["ARG_GATEWAY_KEY"] = _upstage_key()
    cases = load_raw()[: a.limit or None]
    rules = rules_text()
    usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost": 0.0, "unparsed": []}

    def one(c):
        prompt = rules + "\n## Cases\n" + case_block(c) + "\n\nNow output one JSON line for this case.\n"
        r = ac.call_llm(SOLAR_LABELER, prompt, 0.0, a.max_tokens)
        return c["id"], r
    votes = {}
    with cf.ThreadPoolExecutor(max_workers=a.workers) as ex:
        for cid, r in ex.map(one, cases):
            usage["calls"] += 1
            usage["prompt_tokens"] += r["prompt_tokens"]
            usage["completion_tokens"] += r["completion_tokens"]
            usage["cost"] += r["cost_header"] if r.get("cost_header") is not None else (r.get("cost_estimate") or 0.0)
            v = LL.parse_votes(r["text"], [cid]).get(cid)
            if v:
                votes[cid] = v
            else:
                usage["unparsed"].append(cid)
    (WORK / "solar_votes.json").write_text(json.dumps(votes, ensure_ascii=False, indent=1), encoding="utf-8")
    (WORK / "solar_usage.json").write_text(json.dumps(usage, indent=1), encoding="utf-8")
    print({k: (len(v) if isinstance(v, list) else v) for k, v in usage.items()}, "votes", len(votes))


def claude_votes(ids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for n in range(_n_batches()):
        f = WORK / f"batch_{n:02d}.claude.txt"
        if f.exists():
            out.update(LL.parse_votes(f.read_text(encoding="utf-8"), ids))
    return out


def _votes() -> tuple[dict, dict]:
    ids = [c["id"] for c in load_raw()]
    return claude_votes(ids), json.loads((WORK / "solar_votes.json").read_text(encoding="utf-8"))


def cmd_agree(_a) -> None:
    cv, sv = _votes()
    ag = LL.agreement({k: v["label"] for k, v in cv.items()}, {k: v["label"] for k, v in sv.items()})
    print(json.dumps({k: ag[k] for k in ("n", "raw", "kappa")} | {"disagree": len(ag["disagree"]),
                                                                    "claude_missing": 94 - len(cv), "solar_missing": 94 - len(sv)}))
    (WORK / "agreement.json").write_text(json.dumps(ag, indent=1), encoding="utf-8")


def cmd_pack(_a) -> None:
    """불일치 케이스를 한 파일(원문 포함, 외부 전용)로 모아 조정자가 읽는다."""
    cv, sv = _votes()
    ag = json.loads((WORK / "agreement.json").read_text(encoding="utf-8"))
    by = {c["id"]: c for c in load_raw()}
    parts = []
    for i in ag["disagree"]:
        parts.append(f'### {i}\nclaude={cv[i]["label"]} ({cv[i]["reason"]})\n{SOLAR_LABELER}={sv[i]["label"]} ({sv[i]["reason"]})\n```\n{capped(by[i])}\n```')
    (WORK / "disagreements.md").write_text("\n\n".join(parts), encoding="utf-8")
    print(len(parts), "cases ->", WORK / "disagreements.md")


def cmd_finalize(a) -> None:
    """adjudication.json({id: [label, note]})과 두 투표로 커밋용 라벨 파일을 만든다. 원문 조각이 새지 않았는지 검사한다."""
    cv, sv = _votes()
    adj = json.loads(pathlib.Path(a.adjudication).read_text(encoding="utf-8"))
    ids = [c["id"] for c in load_raw()]
    final = {}
    for i in ids:
        if cv[i]["label"] == sv[i]["label"]:
            final[i] = (cv[i]["label"], "")
        else:
            lab, note = adj[i]
            final[i] = (lab, note)
    rows = LL.build_rows(ids, {"claude": {k: v["label"] for k, v in cv.items()}, SOLAR_LABELER: {k: v["label"] for k, v in sv.items()}}, final)
    frags = [ln.strip() for c in load_raw() for ln in c["log"].splitlines() if len(ln.strip()) >= 25]
    errs = LL.validate_rows(rows, frags)
    if errs:
        raise SystemExit("\n".join(errs[:20]))
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print("wrote", out, len(rows))


def cmd_eval_cases(a) -> None:
    """실호출용 케이스 파일(원문 포함, 외부 전용)과 labels.json 을 만든다."""
    labs = {r["id"]: r for r in map(json.loads, pathlib.Path(a.labels).read_text(encoding="utf-8").splitlines())}
    d = EXT / "logsage_eval"
    d.mkdir(parents=True, exist_ok=True)
    rows = [{"id": c["id"], "category": labs[c["id"]]["label"], "expected_root_cause": labs[c["id"]]["label"], "evidence": c["log"]} for c in load_raw()]
    (d / "cases.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    (d / "labels.json").write_text(json.dumps(list(L.LABELS)), encoding="utf-8")
    print("wrote", d, len(rows))


def cmd_score(a) -> None:
    """arg run 결과 JSON 에서 정답률과 근거 위치 정확도를 센다. 요약만 출력한다(원문 없음)."""
    res = json.loads(pathlib.Path(a.result).read_text(encoding="utf-8"))
    by = {c["id"]: c for c in load_raw()}
    calls = res["calls"] if "calls" in res else res["run"]["calls"]
    rows = []
    for c in calls:
        raw = by[c["case_id"]]
        loc = LL.locate(c["text"], raw["log"], tuple(raw["evidence_lines"]))
        rows.append({"id": c["case_id"], "label": c.get("label"), "expected": c.get("expected") or None, **loc})
    n = len(rows)
    meas = [r for r in rows if r["measurable"]]
    summ = {"calls": n, "measurable": len(meas), "hit_any": sum(r["hit_any"] for r in meas),
            "all_in": sum(r["all_in"] for r in meas), "no_quote": n - len(meas),
            "quotes": sum(r["quotes"] for r in rows), "located": sum(r["located"] for r in rows), "in_region": sum(r["in_region"] for r in rows)}
    pathlib.Path(a.out).write_text(json.dumps({"summary": summ, "rows": rows}, indent=1), encoding="utf-8")
    print(json.dumps(summ))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("prompts").set_defaults(f=cmd_prompts)
    p = sp.add_parser("claude"); p.add_argument("--workers", type=int, default=4); p.add_argument("--force", action="store_true"); p.set_defaults(f=cmd_claude)
    p = sp.add_parser("solar"); p.add_argument("--workers", type=int, default=4); p.add_argument("--max-tokens", type=int, default=6000); p.add_argument("--limit", type=int, default=0); p.set_defaults(f=cmd_solar)
    sp.add_parser("agree").set_defaults(f=cmd_agree)
    sp.add_parser("pack").set_defaults(f=cmd_pack)
    p = sp.add_parser("finalize"); p.add_argument("--adjudication", required=True); p.add_argument("--out", required=True); p.set_defaults(f=cmd_finalize)
    p = sp.add_parser("eval-cases"); p.add_argument("--labels", required=True); p.set_defaults(f=cmd_eval_cases)
    p = sp.add_parser("score"); p.add_argument("--result", required=True); p.add_argument("--out", required=True); p.set_defaults(f=cmd_score)
    a = ap.parse_args(argv)
    a.f(a)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
