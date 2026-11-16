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
import re
import os
import pathlib
import socket
import sys
import tempfile
import time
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


CONNECT_RETRY_DELAYS_S = (1, 2, 4, 8, 15)


def _connect_failed(e: BaseException) -> bool:
    """요청이 서버에 닿기 전에 실패했는가(연결 거부·DNS 미해결). 이때만 재시도해도 같은 요청이 두 번 처리되지 않는다."""
    reason = getattr(e, "reason", None)
    return isinstance(e, urllib.error.URLError) and not isinstance(e, urllib.error.HTTPError) \
        and isinstance(reason, (ConnectionRefusedError, socket.gaierror))


def _open(opener_open, req, timeout: int, sleep=None):
    """막 뜬 Job 파드는 네트워크 정책이 적용되기 전 몇 초 동안 API 연결이 거부될 수 있다(#167 실측: 시작 1초 안에 거부).
    연결 단계 실패만 짧게 재시도하고, 응답을 받은 뒤의 오류(HTTP 오류·타임아웃)는 그대로 올린다."""
    for delay in (*CONNECT_RETRY_DELAYS_S, None):
        try:
            return opener_open(req, timeout=timeout)
        except urllib.error.URLError as e:
            if delay is None or not _connect_failed(e):
                raise
            print(f"API 연결 실패({type(e.reason).__name__}), {delay}초 뒤 다시 시도", file=sys.stderr)
            (sleep or time.sleep)(delay)
    raise AssertionError("unreachable")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):          # 리디렉션을 따라가면 Authorization 이 다른 호스트로 복사된다
        return None


def export_url(api_url: str, project: str, dataset_id: str) -> str:
    return f"{api_url.rstrip('/')}/v1/projects/{urllib.parse.quote(project, safe='')}/datasets/{urllib.parse.quote(dataset_id, safe='')}/export.jsonl"


def fetch_from_api(api_url: str, token: str, project: str, dataset_id: str, dest_dir: pathlib.Path, expected_digest: str) -> pathlib.Path:
    """ARG 에 저장된 데이터셋 아이템을 이 실행의 프로젝트·데이터셋 export 에서만 읽는다(토큰은 이 한 주소에만, 리디렉션·프록시 없음).
    다른 프로젝트의 export 를 source_uri 로 가리켜 Job 토큰으로 대신 읽게 하는 경로(confused deputy)를 막는다."""
    url = export_url(api_url, project, dataset_id)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    req = urllib.request.Request(url, headers={"User-Agent": "arg-job", "Authorization": f"Bearer {token}"})
    try:
        with _open(opener.open, req, timeout=60) as r:
            data = r.read(MAX_DATASET_BYTES + 1)
    except (urllib.error.URLError, TimeoutError) as e:
        raise JobError(f"ARG 에서 데이터셋을 읽지 못했다: {type(e).__name__}")
    if len(data) > MAX_DATASET_BYTES:
        raise JobError("데이터셋이 너무 크다(최대 50MB)")
    dest = dest_dir / "cases.jsonl"
    dest.write_bytes(data)
    return _check_digest(dest, expected_digest)


def _check_digest(dest: pathlib.Path, expected_digest: str) -> pathlib.Path:
    from . import common as ac
    try:
        got = ac.cases_digest(dest)
    except Exception:
        raise JobError("데이터셋을 읽을 수 없다(JSONL 형식과 필수 필드를 확인)")
    if expected_digest and got != expected_digest:
        raise JobError(f"데이터셋 지문이 승인된 값과 다르다(기대 {expected_digest}, 실제 {got})")
    return dest


def fetch_dataset(uri: str, dest_dir: pathlib.Path, expected_digest: str) -> pathlib.Path:
    """데이터셋(JSONL)을 dest_dir 로 가져와 지문을 확인한다. 승인된 데이터셋과 다르면 JobError. 외부 주소에는 토큰을 붙이지 않는다."""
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
    elif parsed.scheme == "https":
        req = urllib.request.Request(uri, headers={"User-Agent": "arg-job"})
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
    return _check_digest(dest, expected_digest)


def fetch_prompt_version(api_url: str, token: str, project: str, ref: str, dest_dir: pathlib.Path) -> tuple[str, str]:
    """프롬프트 저장소의 `name@vN` 본문을 이 프로젝트의 API 에서만 읽어 dest_dir 에 쓴다(토큰은 이 한 주소에만, 리디렉션·프록시 없음).
    반환: (--prompt 로 넘길 안전한 파일 이름, 내용 지문). API 가 알려 준 지문과 받은 본문의 지문이 다르면 JobError."""
    from . import versions as ver
    prompt_digest = ver.prompt_digest
    name, v = ver.split_ref(ref)
    if v is None:
        raise JobError(f"프롬프트 저장소 지정은 name@vN 형식이어야 한다: {ref[:80]!r}")
    url = (f"{api_url.rstrip('/')}/v1/projects/{urllib.parse.quote(project, safe='')}/prompts/"
           f"{urllib.parse.quote(name, safe='')}/versions/{v}")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    req = urllib.request.Request(url, headers={"User-Agent": "arg-job", "Authorization": f"Bearer {token}"})
    try:
        with _open(opener.open, req, timeout=60) as r:
            data = json.loads(r.read(1024 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise JobError(f"ARG 프롬프트 저장소에서 {ref[:80]} 를 읽지 못했다(HTTP {e.code})")
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise JobError(f"ARG 프롬프트 저장소에서 {ref[:80]} 를 읽지 못했다: {type(e).__name__}")
    body = data.get("body")
    if not isinstance(body, str) or not body:
        raise JobError("프롬프트 본문이 비어 있다")
    digest = prompt_digest(body)
    if data.get("digest") and data["digest"] != digest:
        raise JobError(f"프롬프트 본문 지문이 API 가 알려 준 값과 다르다(기대 {data['digest']}, 실제 {digest})")
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{name}@v{v}").strip("._") or "prompt"
    dest_dir.mkdir(parents=True, exist_ok=True)
    (dest_dir / f"{safe}.txt").write_text(body, encoding="utf-8")
    return safe, digest


def upload(api_url: str, token: str, project: str, run_id: str, body: dict, timeout: int = 60) -> int:
    url = f"{api_url.rstrip('/')}/v1/projects/{project}/runs/{run_id}/result"
    req = urllib.request.Request(url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with _open(urllib.request.urlopen, req, timeout=timeout) as r:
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
        uri, ds_id = _env("ARG_DATASET_URI"), _env("ARG_DATASET_ID")
        cases = (fetch_dataset(uri, work, _env("ARG_DATASET_DIGEST")) if uri or not ds_id
                 else fetch_from_api(api_url, token, project, ds_id, work, _env("ARG_DATASET_DIGEST")))
        # 결과의 dataset.id 는 파일 이름에서 온다: 임시 이름(cases)이 아니라 등록된 데이터셋 이름으로 둔다
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", _env("ARG_DATASET_NAME"))[:100].strip("._")
        if safe:
            cases = cases.rename(cases.with_name(f"{safe}.jsonl"))
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f"{run_id}.json"
        judge = _env("ARG_JUDGE", "none")
        prompt_ref = _env("ARG_PROMPT_ID", required=True)
        prompt_name_arg, prompts_dir_arg, source_args = prompt_ref, _env("ARG_PROMPTS_DIR"), []
        if _env("ARG_PROMPT_SOURCE") == "registry":      # 프롬프트 저장소 버전: 본문을 API 에서 받아 임시 폴더에 두고 그 이름으로 실행한다
            prompt_name_arg, _digest = fetch_prompt_version(api_url, token, project, prompt_ref, work / "registry-prompts")
            prompts_dir_arg = str(work / "registry-prompts")
            source_args = ["--prompt-ref", prompt_ref, "--prompt-source", "registry"]
        # `arg run` 과 같은 파서를 거친다: 직접 만든 Namespace 는 나중에 추가된 옵션(max_cost_usd 등)을 빠뜨려 모든 클러스터 실행이 실패했다
        argv = ["run", "--ref", _env("ARG_REF", "adhoc"), "--run-id", run_id, "--model", _env("ARG_MODEL", required=True),
                "--prompt", prompt_name_arg, *source_args, "--cases", str(cases), "--judge", judge,
                "--repeats", _env("ARG_REPEATS", "3"), "--workers", _env("ARG_WORKERS", "4"), "--max-tokens", _env("ARG_MAX_TOKENS", "120"),
                "--temperature", _env("ARG_TEMPERATURE", "0.0"), "--out", str(out), "--flush-wait", _env("ARG_FLUSH_WAIT", "15")]
        if prompts_dir_arg:
            argv += ["--prompts-dir", prompts_dir_arg]
        if judge == "none":
            argv += ["--cross-judge", "none"]
        elif _env("ARG_CROSS_JUDGE"):
            argv += ["--cross-judge", _env("ARG_CROSS_JUDGE")]   # 차트 evalJob.crossJudge(#262). 없으면 arg run 기본값
        if not trace_store.from_env().configured:
            argv.append("--no-trace")
        rc = cli.main(argv)
        if rc not in (0, None) or not out.exists():
            raise JobError(f"평가 실행이 실패했다(arg run 종료 코드 {rc})")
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
