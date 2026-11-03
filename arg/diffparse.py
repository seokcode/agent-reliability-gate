"""통합 diff(git diff 출력) 파서 — PR 점검(arg pr-check)의 입력을 파일별 추가 줄로 바꾼다.

diff 는 **신뢰할 수 없는 입력**이다(PR 작성자가 쓴 내용). 이 모듈은 문자열을 읽기만 하고 아무것도 실행하지 않는다.
헝크 머리글(`@@ -a,b +c,d @@`)의 줄 수를 세어 헝크 안의 `--- ` 로 시작하는 삭제 줄을 파일 머리글로 오인하지 않는다."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass
class FileDiff:
    path: str
    status: str = "modified"                       # added | deleted | modified | renamed | binary
    added: list[tuple[int, str]] = field(default_factory=list)      # (새 파일 줄 번호, 줄 내용)
    removed: int = 0
    raw: list[str] = field(default_factory=list)   # 헝크 머리글 + 본문(문맥 줄 포함). LLM 판정기에 맥락을 주려고 보관한다


def _clean_path(p: str) -> str:
    p = p.split("\t")[0].strip()
    if p.startswith('"') and p.endswith('"'):
        p = p[1:-1]
    return p[2:] if p[:2] in ("a/", "b/") else p


def parse(text: str) -> list[FileDiff]:
    files: list[FileDiff] = []
    cur: FileDiff | None = None
    old_left = new_left = 0
    new_no = 0
    lines = (text or "").splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i]
        i += 1
        if old_left > 0 or new_left > 0:                         # 헝크 본문: 줄 수로 경계를 정한다
            if cur is not None:
                cur.raw.append(ln)
            if ln.startswith("\\"):                              # "\ No newline at end of file"
                continue
            tag, body = (ln[:1], ln[1:])
            if tag == "+":
                if cur is not None:
                    cur.added.append((new_no, body))
                new_no += 1
                new_left -= 1
            elif tag == "-":
                if cur is not None:
                    cur.removed += 1
                old_left -= 1
            else:                                                # 문맥 줄(공백) 또는 빈 줄
                new_no += 1
                old_left -= 1
                new_left -= 1
            continue
        if ln.startswith("diff --git "):
            parts = ln.split(" ")
            cur = FileDiff(path=_clean_path(parts[-1]) if len(parts) >= 4 else "?")
            files.append(cur)
        elif cur is not None and ln.startswith("new file mode"):
            cur.status = "added"
        elif cur is not None and ln.startswith("deleted file mode"):
            cur.status = "deleted"
        elif cur is not None and ln.startswith("rename to "):
            cur.status, cur.path = "renamed", ln[len("rename to "):].strip()
        elif cur is not None and ln.startswith("Binary files "):
            cur.status = "binary"
        elif ln.startswith("+++ "):
            if cur is None:                                      # diff --git 머리글 없는 단순 diff
                cur = FileDiff(path="?")
                files.append(cur)
            p = ln[4:].strip()
            if p != "/dev/null":
                cur.path = _clean_path(p)
        elif ln.startswith("--- ") and cur is not None and cur.path == "?":
            p = ln[4:].strip()
            if p != "/dev/null":
                cur.path = _clean_path(p)
        else:
            m = _HUNK.match(ln)
            if m and cur is not None:
                cur.raw.append(ln)
                old_left = int(m.group(2)) if m.group(2) is not None else 1
                new_left = int(m.group(4)) if m.group(4) is not None else 1
                new_no = int(m.group(3))
    return files


def stats(files: list[FileDiff]) -> dict:
    return {"files": len(files), "added": sum(len(f.added) for f in files), "removed": sum(f.removed for f in files)}
