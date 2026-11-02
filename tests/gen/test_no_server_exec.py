"""사용자 정답 코드 실행(oracle_exec)과 그 격리 한계, 그리고 '서버 쪽 실행 경로가 없다'는 것의 증명.

착수 조건(브레인스토밍 합의): 사용자 코드는 사용자 자기 CI 러너에서만 돈다. 서버·Job 경로가 arg.gen 을 가져오기 시작하면 이 시험이 실패한다."""
import ast
import json
import pathlib
import sys

import pytest

from arg.gen import build as gb, oracle, oracle_exec, spec as gs

ARG = pathlib.Path(__file__).resolve().parents[2] / "arg"
SERVER_SIDE = [*sorted((ARG / "api").glob("*.py")), ARG / "executors.py", ARG / "executor.py", ARG / "job_entry.py",
               ARG / "runner.py", ARG / "adapter.py", ARG / "policy.py", *sorted((ARG / "db").glob("*.py")),
               *sorted((ARG / "adapters").glob("*.py"))]


def _imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out += [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            out.append(("." * n.level) + (n.module or ""))
            out += [("." * n.level) + (n.module or "") + "." + a.name for a in n.names]
    return out


def test_server_side_modules_never_import_the_generator():
    offenders = {p.name: i for p in SERVER_SIDE for i in _imports(p) if "gen" in i.split(".") and ("arg" in i or i.startswith("."))}
    assert not offenders, f"서버·Job 경로가 arg.gen 을 가져온다: {offenders}"


def test_only_oracle_module_references_exec_module():
    refs = sorted(p.relative_to(ARG).as_posix() for p in ARG.rglob("*.py")
                  if p.name != "oracle_exec.py" and "oracle_exec" in p.read_text(encoding="utf-8"))
    assert refs == ["gen/oracle.py"]


def test_exec_kinds_are_refused_without_explicit_allow():
    with pytest.raises(oracle.OracleError, match="allow-exec"):
        oracle.make_oracle({"kind": "python", "path": "x.py"}, allow_exec=False)
    with pytest.raises(oracle.OracleError, match="allow-exec"):
        oracle.make_oracle({"kind": "cmd", "argv": ["x"]}, allow_exec=False)


# ----------------------------------------------------------------------------- 실행 규약
def _script(tmp_path, body):
    p = tmp_path / "orc.py"
    p.write_text("import sys, json, os\nd = json.load(sys.stdin)\n" + body, encoding="utf-8")
    return p


def test_python_oracle_roundtrip(tmp_path):
    p = _script(tmp_path, "print(json.dumps({'outputs': ['big' if i['n'] > 5 else 'small' for i in d['inputs']]}))")
    o = oracle.make_oracle({"kind": "python", "path": str(p)}, allow_exec=True)
    assert o.batch([{"n": 9}, {"n": 1}]) == ["big", "small"]


def test_secrets_are_not_passed_to_user_code(tmp_path, monkeypatch):
    monkeypatch.setenv("ARG_GATEWAY_KEY", "sk-should-not-leak")
    monkeypatch.setenv("UPSTAGE_API_KEY", "up-should-not-leak")
    p = _script(tmp_path, "print(json.dumps({'outputs': [sorted(k for k in os.environ if 'KEY' in k or 'TOKEN' in k or 'SECRET' in k) for _ in d['inputs']]}))")
    assert oracle.make_oracle({"kind": "python", "path": str(p)}, True).batch([{}]) == [[]]


def test_timeout_bad_json_wrong_length_and_exit_code(tmp_path):
    slow = _script(tmp_path, "import time; time.sleep(5)")
    with pytest.raises(oracle.OracleError, match="초"):
        oracle.make_oracle({"kind": "python", "path": str(slow), "timeout_s": 0.5}, True).batch([{}])
    bad = _script(tmp_path, "print('not json')")
    with pytest.raises(oracle.OracleError, match="JSON"):
        oracle.make_oracle({"kind": "python", "path": str(bad)}, True).batch([{}])
    short = _script(tmp_path, "print(json.dumps({'outputs': []}))")
    with pytest.raises(oracle.OracleError, match="같은 개수"):
        oracle.make_oracle({"kind": "python", "path": str(short)}, True).batch([{}])
    boom = _script(tmp_path, "sys.exit(3)")
    with pytest.raises(oracle.OracleError, match="종료 코드 3"):
        oracle.make_oracle({"kind": "python", "path": str(boom)}, True).batch([{}])


def test_cmd_oracle_uses_argv_without_a_shell(tmp_path):
    p = _script(tmp_path, "print(json.dumps({'outputs': ['ok' for _ in d['inputs']]}))")
    o = oracle.make_oracle({"kind": "cmd", "argv": [sys.executable, "-I", str(p)]}, True)
    assert o.batch([{}, {}]) == ["ok", "ok"]
    with pytest.raises(oracle.OracleError):
        oracle.make_oracle({"kind": "cmd", "argv": "echo hi"}, True)       # 셸 문자열은 받지 않는다
    with pytest.raises(oracle.OracleError, match="실행하지 못했다"):
        oracle.make_oracle({"kind": "cmd", "argv": ["/no/such/binary"]}, True).batch([{}])


def test_user_oracle_with_independent_alt_builds_end_to_end(tmp_path):
    p = _script(tmp_path, "print(json.dumps({'outputs': ['a' if i['n'] % 2 == 0 else 'b' for i in d['inputs']]}))")
    s = gs.load({"version": 1, "name": "ex", "seed": 3, "count": 20,
                 "columns": [{"name": "n", "type": "int", "min": 0, "max": 99}],
                 "oracle": {"kind": "python", "path": str(p)},
                 "oracle_alt": {"kind": "expr", "expr": "'a' if n % 2 == 0 else 'b'"}})
    res = gb.build(s, allow_exec=True)
    assert res["report"]["ok"]
    assert json.loads(json.dumps(res["meta"]))["oracle_kind"] == "python"
