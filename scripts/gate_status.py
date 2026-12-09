"""`arg gate` 결과(out/gate.json)를 GitHub 에 돌려보낸다(#26): head SHA 의 commit status 와 PR 의 단일 upsert 코멘트.

사용(GitHub Actions 안에서; gh CLI 와 GH_TOKEN 이 있다고 가정):
  python scripts/gate_status.py --gate out/gate.json --repo OWNER/REPO --sha <head sha> [--pr 12] [--comment-file out/comment.md]
                                [--context arg/gate] [--target-url <run url>] [--fork]

- status 는 GitHub 의 4가지 상태(success/failure/error/pending)로 매핑한다: pass·warn → success, fail → failure,
  not_ready → failure(릴리스를 막는 것과 같은 의미; --not-ready-state 로 바꿀 수 있다), 입력 오류·읽기 실패 → error.
- 코멘트는 마커(<!-- arg-gate -->)가 있고 **봇이 쓴** 코멘트만 갱신하고 없으면 새로 만든다(여러 번 실행해도 코멘트가 쌓이지 않고,
  사람이 같은 마커를 붙여 써도 건드리지 않는다).
- **fork PR**(`--fork`) 은 토큰이 읽기 전용이라 status·코멘트를 올리지 않고 사유만 출력한 채 성공으로 끝난다(job summary 가 대체).
  `pull_request_target` 은 보안상 쓰지 않는다. 권한 오류(403)는 `--best-effort`(기본) 일 때 경고만 하고 job 을 실패시키지 않는다.
- 토큰은 환경(GH_TOKEN)으로만 받으며 이 스크립트는 값을 출력하지 않는다.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
from typing import Callable

MARKER = "<!-- arg-gate -->"
STATE = {"pass": "success", "warn": "success", "fail": "failure", "not_ready": "failure", "observed": "success",
         "awaiting_approval": "pending"}      # #329: 정책이 승인을 요구하는 warn. approver 가 서버에서 override 하면 통과
DESC = {
    "pass": "ARG gate 통과",
    "warn": "ARG gate 경고(차단 아님)",
    "fail": "ARG gate 실패: 승인된 기준 위반 또는 입력 오류",
    "not_ready": "ARG gate 판정 불가: 데이터셋·기준값 승인 필요",
}


class GhError(RuntimeError):
    def __init__(self, msg: str, status: int | None = None):
        super().__init__(msg)
        self.status = status


def gh_api(args: list[str], stdin: str | None = None) -> str:
    """gh api 호출. 실패 시 GhError(상태 코드가 있으면 포함). 토큰·응답 본문 전체는 오류 메시지에 싣지 않는다."""
    p = subprocess.run(["gh", "api", *args], input=stdin, capture_output=True, text=True, encoding="utf-8")
    if p.returncode != 0:
        err = (p.stderr or "").strip().splitlines()[-1:] or ["gh api 실패"]
        status = 403 if "403" in (p.stderr or "") else (404 if "404" in (p.stderr or "") else None)
        raise GhError(err[0][:200], status)
    return p.stdout


def load_gate(path: pathlib.Path) -> tuple[str, str]:
    """(decision, 설명). 파일이 없거나 형식이 틀리면 ('error', 사유)."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        decision = doc["decision"]
        if decision not in STATE:
            return "error", f"알 수 없는 결정 값: {decision!r}"
        if doc.get("mode") == "observe":      # 관찰 모드(#328): 실제 결정은 설명에 남기고 status 는 성공으로 게시해 병합을 막지 않는다
            return "observed", f"ARG gate 관찰 모드: 실제 결정 {decision}, 병합 차단 안 함"
        if decision == "warn" and doc.get("requires_approval"):
            return "awaiting_approval", "ARG gate 경고: 팀 정책상 approver 승인(사유 기록) 전에는 통과하지 않는다"
        warn = sum(1 for r in doc.get("reasons", []) if r.get("severity") == "warn" and r.get("enforced"))
        desc = DESC[decision] + (f" ({warn}건)" if decision == "warn" and warn else "")
        return decision, desc
    except FileNotFoundError:
        return "error", "gate 결과 파일이 없다(arg gate 가 실행되지 않았다)"
    except (ValueError, KeyError, TypeError) as e:
        return "error", f"gate 결과를 읽을 수 없다({type(e).__name__})"


def status_payload(decision: str, description: str, context: str, target_url: str | None, not_ready_state: str = "failure") -> dict:
    state = "error" if decision == "error" else (not_ready_state if decision == "not_ready" else STATE[decision])
    body = {"state": state, "context": context, "description": description[:140]}      # GitHub 제한: 140자
    if target_url:
        body["target_url"] = target_url
    return body


def post_status(repo: str, sha: str, payload: dict, api: Callable = gh_api) -> None:
    api(["-X", "POST", f"repos/{repo}/statuses/{sha}", "--input", "-"], stdin=json.dumps(payload))


def upsert_comment(repo: str, pr: int, body: str, api: Callable = gh_api, marker: str = MARKER) -> str:
    """마커가 있는 봇 코멘트가 있으면 PATCH, 없으면 POST. 'updated' 또는 'created' 를 돌려준다.
    워크플로마다 다른 마커를 쓰면 서로의 코멘트를 덮어쓰지 않는다(arg.yml 은 기본, arg-pr-eval.yml 은 arg-pr-eval)."""
    text = body if body.lstrip().startswith(marker) else f"{marker}\n{body}"
    comments = json.loads(api([f"repos/{repo}/issues/{pr}/comments", "--paginate", "--slurp"]) or "[]")
    flat = [c for page in comments for c in (page if isinstance(page, list) else [page])]
    mine = [c for c in flat if c.get("body", "").lstrip().startswith(marker) and (c.get("user") or {}).get("type") == "Bot"]
    payload = json.dumps({"body": text})
    if mine:
        api(["-X", "PATCH", f"repos/{repo}/issues/comments/{mine[-1]['id']}", "--input", "-"], stdin=payload)
        return "updated"
    api(["-X", "POST", f"repos/{repo}/issues/{pr}/comments", "--input", "-"], stdin=payload)
    return "created"


def run(argv: list[str], api: Callable = gh_api) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--gate", type=pathlib.Path, required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--sha", required=True)
    ap.add_argument("--pr", type=int)
    ap.add_argument("--comment-file", type=pathlib.Path)
    ap.add_argument("--context", default="arg/gate")
    ap.add_argument("--target-url")
    ap.add_argument("--not-ready-state", choices=["failure", "pending", "error", "success"], default="failure",
                    help="success 는 0단계(보고만): not_ready 를 성공 상태로 게시하고 설명에 판정 불가를 남긴다")
    ap.add_argument("--fork", action="store_true", help="fork PR: 토큰이 읽기 전용이라 게시를 건너뛴다")
    ap.add_argument("--strict", action="store_true", help="권한 오류도 실패로 처리한다(기본은 경고만)")
    ap.add_argument("--marker", default=MARKER, help="upsert 코멘트를 찾는 마커(HTML 주석). 워크플로마다 다르게")
    a = ap.parse_args(argv)

    decision, desc = load_gate(a.gate)
    if a.fork:
        print(f"fork PR: status/코멘트를 게시하지 않는다(읽기 전용 토큰). 결정={decision}: {desc}")
        return 0
    payload = status_payload(decision, desc, a.context, a.target_url, a.not_ready_state)
    code = 0
    try:
        post_status(a.repo, a.sha, payload, api)
        print(f"status 게시: {a.context} = {payload['state']} ({desc})")
        if a.pr and a.comment_file and a.comment_file.exists():
            print("코멘트 " + upsert_comment(a.repo, a.pr, a.comment_file.read_text(encoding="utf-8"), api, a.marker))
    except GhError as e:
        print(f"경고: GitHub 게시 실패({e.status or '-'}): {e}", file=sys.stderr)
        if a.strict:
            code = 1
    return code


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
