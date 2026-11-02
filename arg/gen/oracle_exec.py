"""사용자 정답 코드 실행 — **사용자 자기 CI 러너에서만** 쓴다. 서버·Job 경로는 이 모듈을 가져오지 않는다
(tests/gen/test_no_server_exec.py 가 arg/api, executors.py, job_entry.py 등의 import 를 검사한다).

규약(언어 무관): 표준입력으로 {"inputs": [ {...}, ... ]} 한 덩어리 JSON 을 주면 표준출력에 {"outputs": [ ... ]} 를 낸다.
  python 종류: {"kind":"python","path":"oracle.py"}  ->  python -I oracle.py  (현재 인터프리터, 사용자 사이트 패키지·환경 무시)
  cmd 종류   : {"kind":"cmd","argv":["./oracle","--flag"]}  -> 셸 없이 argv 그대로 실행
격리의 한계(숨기지 않는다): 별도 프로세스·제한 시간·정리한 환경변수(비밀값 미전달)·출력 크기 제한만 한다. 파일·네트워크 접근을
막는 샌드박스가 아니다. 그래서 신뢰할 수 없는 코드를 서버에서 돌리는 용도로 쓰면 안 되고, 사용자가 자기 CI 에서 자기 코드를 돌리는
경우(자기 pytest 를 돌리는 것과 같은 위험)만 지원한다."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

from .oracle import OracleError

MAX_OUT = 50 * 1024 * 1024
MAX_TIMEOUT = 600
_KEEP_ENV = ("PATH", "SYSTEMROOT", "SystemRoot", "COMSPEC", "TEMP", "TMP", "TMPDIR", "HOME", "LANG", "LC_ALL")


def _clean_env() -> dict:
    """비밀값(API 키·토큰 등)이 사용자 코드로 새지 않게 최소한의 환경변수만 넘긴다."""
    env = {k: os.environ[k] for k in _KEEP_ENV if k in os.environ}
    env["PYTHONIOENCODING"] = "utf-8"
    return env


class ExecOracle:
    kind = "exec"

    def __init__(self, argv: list[str], cwd: str, timeout_s: float):
        self.argv, self.cwd, self.timeout_s = argv, cwd, timeout_s

    def batch(self, inputs: list[dict]) -> list:
        payload = json.dumps({"inputs": inputs}, ensure_ascii=False).encode("utf-8")
        try:
            p = subprocess.run(self.argv, input=payload, capture_output=True, cwd=self.cwd, env=_clean_env(),
                               timeout=self.timeout_s, shell=False)
        except subprocess.TimeoutExpired:
            raise OracleError(f"오라클이 {self.timeout_s:g}초 안에 끝나지 않았다") from None
        except OSError as e:
            raise OracleError(f"오라클을 실행하지 못했다: {e}") from None
        if p.returncode != 0:
            raise OracleError(f"오라클이 종료 코드 {p.returncode} 로 끝났다: " + p.stderr.decode("utf-8", "replace")[:500])
        if len(p.stdout) > MAX_OUT:
            raise OracleError("오라클 출력이 너무 크다")
        try:
            doc = json.loads(p.stdout.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise OracleError(f"오라클 출력이 JSON 이 아니다: {e}") from None
        outs = doc.get("outputs") if isinstance(doc, dict) else None
        if not isinstance(outs, list) or len(outs) != len(inputs):
            raise OracleError(f'출력은 {{"outputs": [...]}} 이고 입력과 같은 개수여야 한다(입력 {len(inputs)}개)')
        return outs


def make(cfg: dict) -> ExecOracle:
    timeout = cfg.get("timeout_s", 60)
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not (0 < timeout <= MAX_TIMEOUT):
        raise OracleError(f"timeout_s 는 0 초과 {MAX_TIMEOUT} 이하")
    if cfg.get("kind") == "python":
        path = pathlib.Path(str(cfg.get("path", "")))
        if not path.is_file():
            raise OracleError(f"python 오라클 파일이 없다: {path}")
        return ExecOracle([sys.executable, "-I", str(path.resolve())], str(path.resolve().parent), float(timeout))
    argv = cfg.get("argv")
    if not isinstance(argv, list) or not argv or any(not isinstance(a, str) for a in argv):
        raise OracleError("cmd 오라클의 argv 는 문자열 목록(셸 문자열 아님)")
    cwd = cfg.get("cwd") or os.getcwd()
    return ExecOracle(list(argv), str(cwd), float(timeout))
