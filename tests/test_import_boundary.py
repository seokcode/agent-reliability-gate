"""upstream(LiteLLM·Langfuse·DeepEval) 직접 사용 경계 검사 (계획서 D4, P3).

규칙
1. upstream 패키지(`litellm`, `langfuse`, `deepeval`)는 허용된 모듈에서만 import 한다:
   - `arg/runner.py` : DeepEval 평가 실행기(CI·일회성 Job 에서만 돈다)
   - `arg/adapters/**`: 그 밖의 upstream 연결
2. API·정책·검토 계층(`arg/api/**`, `arg/policy.py`, `arg/review.py`, `arg/executor.py`)은 upstream 래퍼 모듈(`arg.common`, `arg.langfuse`,
   `arg.runner`)도 직접 import 하지 않는다. 필요하면 `arg.adapters` 를 거친다.
이 테스트가 깨지면 upstream 을 adapter 밖에서 쓴 것이다 — adapter 에 기능을 추가하고 거기로 옮긴다.
"""
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1] / "arg"
UPSTREAM = {"litellm", "langfuse", "deepeval"}
UPSTREAM_WRAPPERS = {"arg.common", "arg.langfuse", "arg.runner"}
DIRECT_ALLOWED = {"runner.py"}                       # arg/ 아래 상대 경로(adapters/ 는 별도로 허용)
GUARDED = ("api/", "policy.py", "review.py", "executor.py")


def _imports(path: pathlib.Path, root: pathlib.Path = ROOT):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    rel_pkg = ".".join(["arg", *path.relative_to(root).parts[:-1]])
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:                           # 상대 import 를 절대 이름으로 바꿔 비교한다
                base = rel_pkg.split(".")
                base = base[: len(base) - (node.level - 1)]
                mod = ".".join(base + ([node.module] if node.module else []))
                yield mod
                for a in node.names:
                    yield f"{mod}.{a.name}"
            else:
                yield node.module or ""
                for a in node.names:
                    yield f"{node.module}.{a.name}" if node.module else a.name


def _py_files():
    return [p for p in ROOT.rglob("*.py") if "__pycache__" not in p.parts]


def test_upstream_packages_only_in_allowed_modules():
    bad = []
    for p in _py_files():
        rel = p.relative_to(ROOT).as_posix()
        if rel in DIRECT_ALLOWED or rel.startswith("adapters/"):
            continue
        for name in _imports(p):
            if name.split(".")[0] in UPSTREAM:
                bad.append(f"{rel}: import {name}")
    assert not bad, "adapter 밖에서 upstream 직접 import:\n" + "\n".join(bad)


def test_api_layer_does_not_import_upstream_wrappers():
    bad = []
    for p in _py_files():
        rel = p.relative_to(ROOT).as_posix()
        if not rel.startswith(GUARDED):
            continue
        for name in _imports(p):
            if name in UPSTREAM_WRAPPERS or any(name.startswith(w + ".") for w in UPSTREAM_WRAPPERS):
                bad.append(f"{rel}: import {name}")
    assert not bad, "API/정책 계층이 upstream 래퍼를 직접 import:\n" + "\n".join(bad)


def test_boundary_checker_detects_violations(tmp_path):
    """검사기 자체가 위반을 잡는지(거짓 통과 방지): 절대·상대 import 와 from-import 를 모두 보고한다."""
    pkg = tmp_path / "api"
    pkg.mkdir()
    f = pkg / "x.py"
    lines = ["import litellm", "from langfuse import Langfuse", "from deepeval.metrics import GEval", "import arg.common",
             "from .. import langfuse as lf", "from ..common import call_llm"]
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    names = set(_imports(f, tmp_path))
    assert {"litellm", "langfuse", "deepeval.metrics", "arg.common"} <= names
    assert "arg.langfuse" in names and "arg.common" in names and "arg.common.call_llm" in names      # 상대 import 도 절대 이름으로 잡힌다
