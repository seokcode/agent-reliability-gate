"""GitHub REST 호출(필요한 것만). 네트워크는 주입한 `http(method, url, headers, data) -> (status, headers, body)` 로만 한다.

기본 `urllib_http` 는 리다이렉트를 따라가지 않는다: job 로그는 `Location`(유효 1분)으로 한 번 더 받아야 하는데, 그 주소는 다른 호스트라
**Authorization 헤더를 붙이지 않고** 받는다(토큰이 저장소 호스트 밖으로 새지 않게).
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

API = "https://api.github.com"
MARKER = "<!-- arg-github-app:failure -->"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def urllib_http(method: str, url: str, headers: dict, data: bytes | None, timeout: float = 20.0):
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read()


class GitHubClient:
    def __init__(self, http=urllib_http, api_base: str = API):
        self.http, self.api = http, api_base.rstrip("/")

    def _h(self, token: str, accept: str = "application/vnd.github+json") -> dict:
        return {"Authorization": f"Bearer {token}", "Accept": accept, "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "arg-github-app"}

    def _json(self, method: str, path: str, token: str, body: dict | None = None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = self._h(token)
        if data is not None:
            headers["Content-Type"] = "application/json"
        status, _, resp = self.http(method, self.api + path, headers, data)
        return status, (json.loads(resp) if resp else None)

    def failed_jobs(self, repo: str, run_id: int, token: str) -> list[dict]:
        status, d = self._json("GET", f"/repos/{repo}/actions/runs/{run_id}/jobs?filter=latest&per_page=100", token)
        if status != 200:
            raise PermissionError(f"job 목록을 읽지 못했다(HTTP {status}); Actions 읽기 권한을 확인한다")
        return [j for j in d.get("jobs", []) if j.get("conclusion") in ("failure", "timed_out")]

    def job_log(self, repo: str, job_id: int, token: str) -> str:
        status, headers, body = self.http("GET", f"{self.api}/repos/{repo}/actions/jobs/{job_id}/logs", self._h(token), None)
        if status in (301, 302, 307):
            loc = {k.lower(): v for k, v in headers.items()}.get("location")
            if not loc:
                raise RuntimeError("로그 리다이렉트 주소가 없다")
            status, _, body = self.http("GET", loc, {"User-Agent": "arg-github-app"}, None)      # 토큰 없이 받는다
        if status != 200:
            raise RuntimeError(f"job 로그를 받지 못했다(HTTP {status}); 보관 기간이 지났을 수 있다")
        return body.decode("utf-8", "replace")

    def pulls_for_commit(self, repo: str, sha: str, token: str) -> list[int]:
        status, d = self._json("GET", f"/repos/{repo}/commits/{sha}/pulls", token)
        return [p["number"] for p in (d or [])] if status == 200 else []

    def upsert_comment(self, repo: str, pr: int, body: str, token: str, existing_id: int | None = None) -> int:
        """마커가 든 코멘트가 있으면 갱신하고 없으면 만든다(새로 쌓지 않는다). 코멘트 id 를 돌려준다."""
        if existing_id is None:
            status, items = self._json("GET", f"/repos/{repo}/issues/{pr}/comments?per_page=100", token)
            if status == 200:
                for c in items or []:
                    if MARKER in (c.get("body") or ""):
                        existing_id = c["id"]
                        break
        if existing_id is not None:
            status, d = self._json("PATCH", f"/repos/{repo}/issues/comments/{existing_id}", token, {"body": body})
        else:
            status, d = self._json("POST", f"/repos/{repo}/issues/{pr}/comments", token, {"body": body})
        if status not in (200, 201):
            raise PermissionError(f"PR 코멘트를 쓰지 못했다(HTTP {status}); Pull requests 쓰기 권한을 확인한다")
        return d["id"]
