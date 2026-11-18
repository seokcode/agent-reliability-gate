"""호출 기록 저장(JSONL). 기록 실패는 사용자 호출에 영향을 주지 않는다: 예외를 삼키고 버린 건수만 센다(8-4.3).

저장 전 처리: 입력·출력의 비밀값 가리기(`arg.github_app.logs.mask`), 본문 저장 끄기(`ARG_SDK_STORE_IO=0` 이면 길이·지문만).
파일은 하루 단위가 아니라 하나의 `calls.jsonl` 에 이어 쓴다(회전·보관 기간은 사용자가 정한다, D-27).
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import threading
import time

MAX_FIELD_CHARS = 20000


def _digest(s: str) -> str:
    return hashlib.sha256((s or "").encode("utf-8")).hexdigest()[:16]


class Sink:
    def __init__(self, directory=None, store_io: bool | None = None):
        self.dir = pathlib.Path(directory or os.environ.get("ARG_SDK_RECORD_DIR", ".arg/records"))
        self.store_io = (os.environ.get("ARG_SDK_STORE_IO", "1") not in ("0", "false", "no")) if store_io is None else store_io
        self.dropped = 0
        self.written = 0
        self._lock = threading.Lock()

    @property
    def path(self) -> pathlib.Path:
        return self.dir / "calls.jsonl"

    def _io(self, key: str, text) -> dict:
        from ..github_app.logs import mask
        t = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False, default=str)
        t = t or ""
        out = {f"{key}_chars": len(t), f"{key}_digest": _digest(t)}
        if self.store_io:
            m = mask(t)
            out[key] = m[:MAX_FIELD_CHARS]
            out[f"{key}_truncated"] = len(m) > MAX_FIELD_CHARS
        return out

    def record(self, rec: dict, input_text=None, output_text=None) -> bool:
        """한 호출을 기록한다. 성공 여부를 돌려주고 절대 예외를 던지지 않는다."""
        try:
            row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **rec}
            if input_text is not None:
                row.update(self._io("input", input_text))
            if output_text is not None:
                row.update(self._io("output", output_text))
            line = json.dumps(row, ensure_ascii=False, default=str) + "\n"
            with self._lock:
                self.dir.mkdir(parents=True, exist_ok=True)
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(line)
                self.written += 1
            return True
        except Exception:
            self.dropped += 1
            return False

    def read(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
        return out


_DEFAULT: Sink | None = None


def get_sink() -> Sink:
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = Sink()
    return _DEFAULT


def set_sink(s: Sink | None) -> None:
    global _DEFAULT
    _DEFAULT = s
