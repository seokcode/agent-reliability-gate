"""공개 저장소의 GitHub Actions 실패 로그 수집(읽기 전용).

목적: LogChunks(Travis, 2019년 전후)에는 dependency_conflict·image_pull_error·oom_killed가 거의 없어서,
컨테이너·쿠버네티스 계열 오픈소스 저장소의 최근 실패 실행에서 해당 로그를 보충한다.

안전 규칙:
- 읽기 전용 `gh` 호출만 한다(run list, run view --log-failed, api repos/<r>/license). 쓰기·재실행 없음.
- 저장소 라이선스(SPDX)가 아래 허용 목록일 때만 저장한다. 라이선스·출처 URL을 각 행에 기록한다.
- 이메일·토큰 형태 문자열은 가리고, 앞 40줄(실패 단계 로그의 끝 부분 우선)·3000자로 자른다.
- 로그는 신뢰할 수 없는 입력: 저장만 하고 실행하지 않는다.

사용: python -I arg/datasets/gha.py --repos repos.txt --out data/real/gha_candidates.jsonl --per-repo 15 --max 100
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ALLOWED = {"Apache-2.0", "MIT", "BSD-2-Clause", "BSD-3-Clause", "ISC", "MPL-2.0"}
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
TOKEN = re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|[A-Fa-f0-9]{40,}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{5,})\b")
STAMP = re.compile(r"^\S+\t\S+\t")  # gh --log-failed 형식: "job\tstep\t<timestamp> message"
TS = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+Z ")
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def gh(*args: str, timeout: int = 90) -> str:
    r = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:200])
    return r.stdout


PREFIX = re.compile(r"^[^\t\n]+\t[^\t\n]+\t")  # "<job>\t<step>\t" 접두
ERRLINE = re.compile(r"##\[error\]|\bERROR\b|\bFAIL(?:ED)?\b|\bfatal:|panic:|Traceback|\bError:", re.I)


def clean_views(text: str, before: int = 30, after: int = 4, max_chars: int = 3000, long_before: int = 150, long_after: int = 12, long_chars: int = 8000):
    """실패 구간만 남긴다: 첫 `##[error]`(없으면 첫 오류 형태 줄) 앞 30줄~뒤 4줄.

    예전에는 로그 끝 40줄을 저장했는데, 끝부분은 대부분 `Post job cleanup` 출력이라
    실패 원인이 빠졌다(621건 중 234건). 그래서 오류 줄 주변으로 바꿨다. 오류 줄이 없으면 빈 문자열(버림)."""
    lines = []
    for ln in text.replace("\r", "").split("\n"):
        ln = ANSI.sub("", ln)
        ln = PREFIX.sub("", ln, count=1)
        ln = TS.sub("", ln).rstrip()
        if ln.strip():
            lines.append(ln)
    idx = next((i for i, ln in enumerate(lines) if "##[error]" in ln), None)
    if idx is None:
        idx = next((i for i, ln in enumerate(lines) if ERRLINE.search(ln) and "Post job" not in ln), None)
    if idx is None:
        return "", ""

    def fin(a, b, cap):
        t = "\n".join(lines[max(0, idx - a): idx + b])
        t = EMAIL.sub("<email>", t)
        t = TOKEN.sub("<redacted-token>", t)
        return t[-cap:]

    # 짧은 창(예전 방식)과 넓은 문맥(오류 줄 앞 150줄)을 함께 남겨, 평가가 '창 모양'에 의존하는지 비교할 수 있게 한다
    return fin(before, after, max_chars), fin(long_before, long_after, long_chars)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repos", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--per-repo", type=int, default=15)
    ap.add_argument("--max", type=int, default=100)
    a = ap.parse_args(argv)
    repos = [r.strip() for r in Path(a.repos).read_text(encoding="utf-8").splitlines() if r.strip() and not r.startswith("#")]
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    with out.open("w", encoding="utf-8") as f:
        for repo in repos:
            if total >= a.max:
                break
            try:
                lic = json.loads(gh("api", f"repos/{repo}/license")).get("license", {}).get("spdx_id", "")
            except Exception as e:  # noqa: BLE001
                print(f"skip {repo}: license lookup failed ({e})", file=sys.stderr)
                continue
            if lic not in ALLOWED:
                print(f"skip {repo}: license {lic!r} not in allow list", file=sys.stderr)
                continue
            try:
                runs = json.loads(gh("run", "list", "-R", repo, "--status", "failure", "--limit", str(a.per_repo * 4),
                                     "--json", "databaseId,workflowName,headBranch,url,createdAt"))
            except Exception as e:  # noqa: BLE001
                print(f"skip {repo}: run list failed ({e})", file=sys.stderr)
                continue
            kept = 0
            for run in runs:
                if kept >= a.per_repo or total >= a.max:
                    break
                try:
                    log = gh("run", "view", str(run["databaseId"]), "-R", repo, "--log-failed", timeout=120)
                except Exception as e:  # noqa: BLE001
                    print(f"  {repo}#{run['databaseId']}: {e}", file=sys.stderr)
                    continue
                text, long_text = clean_views(log)
                if len(text) < 60:
                    continue
                row = {
                    "source": "github_actions",
                    "source_id": f"{repo}#{run['databaseId']}",
                    "repo": repo,
                    "workflow": run.get("workflowName"),
                    "url": run.get("url"),
                    "created_at": run.get("createdAt"),
                    "evidence": text,
                    "evidence_long": long_text,
                    "n_lines": text.count("\n") + 1,
                    "license": lic,
                }
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                kept += 1
                total += 1
                time.sleep(0.3)
            print(f"{repo}: kept {kept} (license {lic})")
    print(f"total {total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
