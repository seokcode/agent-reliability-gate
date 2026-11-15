"""일회성 평가 Job 진입점: `python -m arg.job_entry`.

흐름: 데이터셋 가져오기 → **승인된 지문과 일치하는지 검증** → 평가 실행(arg run 과 같은 코드) → 결과를 ARG API 로 업로드.
- DB 에 직접 연결하지 않는다(ARG_DATABASE_URL 을 읽지 않는다). 상태·결과는 API 를 통해서만 저장된다.
- 설정은 환경변수: ARG_RUN_ID, ARG_PROJECT, ARG_API_URL, ARG_API_TOKEN(Secret), ARG_MODEL, ARG_PROMPT_ID, ARG_REPEATS, ARG_JUDGE,
  ARG_REF, ARG_DATASET_URI, ARG_DATASET_DIGEST, ARG_OUT_DIR, ARG_DATA_DIR(프롬프트 폴더 data/ci/prompts 의 부모).
- 실패하면 사유(유형 + 잘린 메시지, 비밀값은 가림)를 API 에 올리고 종료 코드 1. API 에 올리지 못하면 2.
- 데이터셋 URI 는 `https://`, `file://`, 로컬 경로만 허용한다(그 밖의 스킴 거부, 최대 50MB).
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

from . import common

MAX_DATASET_BYTES = 50 * 1024 * 1024


class JobError(Exception):
    """사용자에게 보여 줘도 되는 실패 사유."""


def _env(name: str, default: str | None = None, required: bool = False) -> str:
    v = os.environ.get(name, default)
    if required and not v:
        raise JobError(f"환경변수 {name} 가 필요하다")
    return v or ""


def redact(msg: str, secrets: list[str]) -> str:
    for s in secrets:
        if s and len(s) >= 6:
            msg = msg.replace(s, "***")
    return msg


def _same_origin(uri: str, base: str | None) -> bool:
    if not base:
        return False
    try:
        a, b = urllib.parse.urlsplit(uri), urllib.parse.urlsplit(base)
        return (a.scheme, a.hostname, a.port) == (b.scheme, b.hostname, b.port) and a.path.startswith("/v1/")
    except ValueError:            # 잘못된 포트 등: 같은 출처로 보지 않는다
        return False


def fetch_dataset(uri: str, dest_dir: pathlib.Path, expected_digest: str, api_url: str | None = None, token: str | None = None) -> pathlib.Path:
    """데이터셋(JSONL)을 dest_dir 로 가져와 지문을 확인한다. 승인된 데이터셋과 다르면 JobError.
    ARG API 자체(api_url 과 같은 출처의 /v1/...)에서 읽을 때만 Job 토큰을 붙이고, 그때는 클러스터 안 http 도 허용한다."""
    from . import common as ac
    if not uri:
        raise JobError("데이터셋 위치(ARG_DATASET_URI)가 비어 있다")
    parsed = urllib.parse.urlparse(uri)
    dest = dest_dir / "cases.jsonl"
    if parsed.scheme in ("", "file") or (len(parsed.scheme) == 1 and os.name == "nt"):     # 로컬 경로(윈도 드라이브 문자 포함)
        src = pathlib.Path(urllib.request.url2pathname(parsed.path) if parsed.scheme == "file" else uri)
        if not src.is_file():
            raise JobError("데이터셋 파일을 찾을 수 없다")
        if src.stat().st_size > MAX_DATASET_BYTES:
            raise JobError("데이터셋이 너무 크다(최대 50MB)")
        dest.write_bytes(src.read_bytes())
    elif parsed.scheme == "https" or (parsed.scheme == "http" and _same_origin(uri, api_url)):
        headers = {"User-Agent": "arg-job"}
        if token and _same_origin(uri, api_url):
            headers["Authorization"] = f"Bearer {token}"          # 다른 호스트로는 절대 보내지 않는다
        req = urllib.request.Request(uri, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read(MAX_DATASET_BYTES + 1)
        except (urllib.error.URLError, TimeoutError) as e:
            raise JobError(f"데이터셋을 내려받지 못했다: {type(e).__name__}")
        if len(data) > MAX_DATASET_BYTES:
            raise JobError("데이터셋이 너무 크다(최대 50MB)")
        dest.write_bytes(data)
    else:
        raise JobError(f"허용하지 않는 데이터셋 주소 형식이다({parsed.scheme}:). https, file, 로컬 경로만 쓴다")
    try:
        got = ac.cases_digest(dest)
    except Exception:
        raise JobError("데이터셋을 읽을 수 없다(JSONL 형식과 필수 필드를 확인)")
    if expected_digest and got != expected_digest:
        raise JobError(f"데이터셋 지문이 승인된 값과 다르다(기대 {expected_digest}, 실제 {got})")
    return dest


def upload(api_url: str, token: str, project: str, run_id: str, body: dict, timeout: int = 60) -> int:
    url = f"{api_url.rstrip('/')}/v1/projects/{project}/runs/{run_id}/result"
    req = urllib.request.Request(url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    token = os.environ.get("ARG_API_TOKEN", "")
    secrets = [token, common.cfg("ARG_GATEWAY_KEY", ""), common.cfg("ARG_TRACE_SECRET_KEY", "")]
    try:
        run_id, project = _env("ARG_RUN_ID", required=True), _env("ARG_PROJECT", required=True)
        api_url = _env("ARG_API_URL", required=True)
        if not token:
            raise JobError("ARG_API_TOKEN 이 필요하다")
    except JobError as e:
        print(f"설정 오류: {e}", file=sys.stderr)
        return 2
    out_dir = pathlib.Path(_env("ARG_OUT_DIR", "out"))
    try:
        from . import cli, common as ac
        from .adapters import trace_store
        work = pathlib.Path(tempfile.mkdtemp(prefix="arg-job-"))
        cases = fetch_dataset(_env("ARG_DATASET_URI"), work, _env("ARG_DATASET_DIGEST"), api_url=api_url, token=token)
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f"{run_id}.json"
        judge = _env("ARG_JUDGE", "none")
        ns = argparse.Namespace(
            ref=_env("ARG_REF", "adhoc"), run_id=run_id, model=_env("ARG_MODEL", required=True), prompt=_env("ARG_PROMPT_ID", required=True),
            cases=str(cases), prompts_dir=_env("ARG_PROMPTS_DIR") or None, judge=judge, repeats=int(_env("ARG_REPEATS", "3")),
            workers=int(_env("ARG_WORKERS", "4")), limit=0, max_tokens=int(_env("ARG_MAX_TOKENS", "120")),
            temperature=float(_env("ARG_TEMPERATURE", "0.0")), out=str(out), no_trace=not trace_store.from_env().configured,
            queue=False, flush_wait=int(_env("ARG_FLUSH_WAIT", "15")))
        cli.cmd_run(ns)
        result = json.loads(out.read_text(encoding="utf-8"))
        body = {"status": "succeeded", "result": result, "artifact_uri": out.resolve().as_uri()}
    except JobError as e:
        body = {"status": "failed", "error": redact(f"평가 Job 실패: {e}", secrets)}
    except Exception as e:      # 평가 중 예기치 못한 오류: 유형과 잘린 메시지만 올린다(스택·환경값은 올리지 않는다)
        body = {"status": "failed", "error": redact(f"평가 Job 오류: {type(e).__name__}: {str(e)[:300]}", secrets)}
    code = upload(api_url, token, project, run_id, body)
    if code >= 300:
        print(f"결과 업로드 실패: HTTP {code}", file=sys.stderr)
        return 2
    return 0 if body["status"] == "succeeded" else 1


if __name__ == "__main__":
    raise SystemExit(main())
