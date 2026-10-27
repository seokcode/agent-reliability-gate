"""judge 모델 교체 호환 smoke(#23·#27): 같은 에이전트 실행을 judge 만 바꿔 돌려, 채점이 끝까지 되는지와 결과 형태를 비교한다.
실제 모델 호출이 일어나므로 비용이 든다(기본 설정 약 2만 토큰 이하). **키는 환경변수 ARG_GATEWAY_KEY(예전 이름 LITELLM_API_KEY 도 받음)로만 받고 출력·저장하지 않는다.**

  ARG_GATEWAY_KEY=... python scripts/judge_smoke.py --base-url https://api.upstage.ai --agent solar-mini4 --judges solar-pro4 solar-pro3 solar-mini

--base-url 은 OpenAI 호환 chat completions 를 말하는 주소(게이트웨이 또는 provider 직접)다. LiteLLM 이 아니면 비용은 모름(null)으로 나온다.
출력 JSON 은 --out-dir 에 쓰이고(저장소 밖 경로를 권장), 요약 표만 stdout 에 나온다. 이 smoke 는 '채점이 호환되는가'만 보며 점수가 같은지는 보증하지 않는다."""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]


def summarize(path: pathlib.Path) -> dict:
    d = json.loads(path.read_text(encoding="utf-8"))
    m = {x["name"]: x for x in d["summary"]["metrics"]}
    ev = d["run"]["evaluator"]
    return {"judge": ev.get("judge_model"), "judge_calls": ev.get("judge_calls"), "judge_cost_status": ev.get("judge_cost_status"),
            "cases": len(d["cases"]), "correctness": (m.get("correctness") or {}).get("mean"), "evidence": (m.get("evidence") or {}).get("mean"),
            "evidence_n": (m.get("evidence") or {}).get("n"), "cost_status": {c.get("usage", {}).get("cost_status") for c in d["cases"]} - {None}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--agent", required=True, help="에이전트 모델 alias")
    ap.add_argument("--judges", nargs="+", required=True)
    ap.add_argument("--prompt", default="ci_full")
    ap.add_argument("--limit", type=int, default=4)
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--out-dir", type=pathlib.Path, required=True)
    a = ap.parse_args(argv)
    if not (os.environ.get("ARG_GATEWAY_KEY") or os.environ.get("LITELLM_API_KEY")):
        print("환경변수 ARG_GATEWAY_KEY 가 필요하다(값은 출력하지 않는다)", file=sys.stderr)
        return 2
    a.out_dir.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "ARG_GATEWAY_URL": a.base_url, "PYTHONUTF8": "1", "DEEPEVAL_TELEMETRY_OPT_OUT": "YES",
           "DEEPEVAL_PER_TASK_TIMEOUT_SECONDS_OVERRIDE": "300", "DEEPEVAL_PER_ATTEMPT_TIMEOUT_SECONDS_OVERRIDE": "120"}
    rows, failed = [], False
    for judge in a.judges:
        out = a.out_dir / f"judge_{judge}.json"
        cmd = [sys.executable, "-m", "arg.cli", "run", "--ref", "head", "--run-id", f"smoke-{judge}", "--model", a.agent, "--prompt", a.prompt,
               "--judge", judge, "--repeats", str(a.repeats), "--limit", str(a.limit), "--workers", "2", "--no-trace", "--out", str(out)]
        p = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8")
        if p.returncode != 0 or not out.exists():
            failed = True
            rows.append({"judge": judge, "error": f"exit {p.returncode}: " + " ".join((p.stderr or "").strip().splitlines()[-1:])[:160]})
            continue
        rows.append(summarize(out))
    print(json.dumps(rows, ensure_ascii=False, indent=2, default=list))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
