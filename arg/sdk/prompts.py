"""프롬프트 등록과 버전. 본문 지문(`arg.versions.prompt_digest`)이 바뀌면 새 버전이 된다(PR #264 의 `name@vN` 규칙과 같은 표기).

버전 이력은 기록 폴더의 `prompts.json`(이름 -> 지문 목록)에 둔다. 같은 지문은 같은 버전이다. 파일에서 읽은 프롬프트는 파일이 바뀌면 지문이 바뀌어
PR diff 로 변경을 볼 수 있고, 코드 안 문자열이면 실행 기록의 지문 비교로 변경을 감지한다(`arg calls changes`).
"""
from __future__ import annotations

import json
import pathlib
import re
import threading
from dataclasses import dataclass

from .. import versions

_LOCK = threading.Lock()
_VAR = re.compile(r"\{\{\s*(\w+)\s*\}\}|\{(\w+)\}")


def record_dir() -> pathlib.Path:
    import os
    return pathlib.Path(os.environ.get("ARG_SDK_RECORD_DIR", ".arg/records"))


@dataclass(frozen=True)
class Prompt:
    name: str
    text: str
    digest: str
    version: int

    @property
    def ref(self) -> str:
        return f"{self.name}@v{self.version}"

    def render(self, variables: dict | None = None) -> str:
        """`{{이름}}` 과 `{이름}` 자리를 채운다. 값이 없는 자리는 그대로 두지 않고 오류로 알린다(빈 자리가 조용히 모델에 가지 않게)."""
        variables = variables or {}
        missing = []

        def sub(m):
            k = m.group(1) or m.group(2)
            if k in variables:
                return str(variables[k])
            missing.append(k)
            return m.group(0)
        out = _VAR.sub(sub, self.text)
        if missing:
            raise KeyError(f"프롬프트 `{self.name}` 의 변수 값이 없다: {sorted(set(missing))}")
        return out


def _history_path(dir_: pathlib.Path) -> pathlib.Path:
    return dir_ / "prompts.json"


def _version_for(name: str, digest: str, dir_: pathlib.Path) -> int:
    """이름의 지문 이력에서 이 지문의 순번(1부터). 처음 보는 지문이면 이력 끝에 붙인다. 파일을 쓸 수 없으면 이번 실행 안에서만 센다."""
    with _LOCK:
        p = _history_path(dir_)
        try:
            hist = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        except (OSError, ValueError):
            hist = {}
        digests = hist.setdefault(name, [])
        if digest not in digests:
            digests.append(digest)
            try:
                dir_.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps(hist, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
            except OSError:
                pass
        return digests.index(digest) + 1


def prompt(name: str, text: str | None = None, file: str | None = None, record_directory=None) -> Prompt:
    if (text is None) == (file is None):
        raise ValueError("text 와 file 중 정확히 하나를 준다")
    body = text if text is not None else pathlib.Path(file).read_text(encoding="utf-8")
    d = versions.prompt_digest(body)
    return Prompt(name, body, d, _version_for(name, d, pathlib.Path(record_directory) if record_directory else record_dir()))
