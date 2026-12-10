"""패널 프롬프트에 넣는 한국어 문서·팀 카드·시나리오를 영어로 옮긴다. 원문 지문(sha256)별로 en_cache/ 에 저장해
원문이 바뀐 것만 다시 번역한다. 번역 결과에 한글이 남거나 코드 블록 수가 달라지면 실패로 둔다."""
from __future__ import annotations

import hashlib
import pathlib
import re

CACHE = pathlib.Path(__file__).parent / "en_cache"
HANGUL = re.compile(r"[가-힣ㄱ-ㅎㅏ-ㅣ]")
SYSTEM = """<role>You are a technical translator for software documentation.</role>
<task>Translate the document inside <source> from Korean to English.</task>
<rules>
- Preserve Markdown structure exactly: headings, lists, tables, code fences, links, inline code.
- Keep identifiers, keys, metric names, commands, file paths, numbers and YAML values unchanged.
- Translate Korean comments and strings inside code blocks too. Leave no Korean characters anywhere.
- Do not summarize, add, remove or explain anything.
- Output only the translation, without the <source> tags.
</rules>"""


def chunks(text: str, limit: int = 9000) -> list[str]:
    """빈 줄 경계에서 나눈다(코드 블록 안에서는 나누지 않는다)."""
    out, cur, fence = [], "", False
    for line in text.splitlines(keepends=True):
        cur += line
        if line.lstrip().startswith("```"):
            fence = not fence
        if not fence and len(cur) >= limit and not line.strip():
            out.append(cur)
            cur = ""
    return out + ([cur] if cur else [])


def translate(text: str, call) -> str:
    """call(system, user) -> 번역문. 한글이 없으면 그대로 돌려준다."""
    if not HANGUL.search(text):
        return text
    path = CACHE / f"{hashlib.sha256(text.encode('utf-8')).hexdigest()[:20]}.md"
    if path.is_file():
        return path.read_text(encoding="utf-8")
    parts = []
    for piece in chunks(text):
        for attempt in range(3):
            en = call(SYSTEM, f"<source>\n{piece}\n</source>").strip()
            en = re.sub(r"^<source>\n?|\n?</source>$", "", en)
            left = len(HANGUL.findall(en))
            if left <= 5 and en.count("```") == piece.count("```"):
                break
        else:
            raise RuntimeError(f"번역 실패: 한글 {left}자, 코드 블록 {en.count('```')}/{piece.count('```')}")
        parts.append(en + "\n")
    out = "\n".join(parts)
    CACHE.mkdir(exist_ok=True)
    path.write_text(out, encoding="utf-8")
    return out
