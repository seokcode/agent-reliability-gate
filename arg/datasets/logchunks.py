"""LogChunks(Travis CI 실패 로그, CC BY 4.0, Zenodo 3632351) → ARG 케이스 후보 변환.

목적: 사람이 표시한 "실패 이유 구간(chunk)"을 우리 케이스 형식으로 바꾸고,
8종 라벨에 들어갈 가능성이 있는 후보를 키워드 규칙으로 *추려 낸다*.
규칙은 후보 선별용일 뿐 정답 라벨이 아니다. 정답은 사람(은총·동석)의 독립 라벨링으로 정한다.

다운로드한 데이터는 신뢰할 수 없는 입력이다: XML은 표준 라이브러리 파서만 쓰고(외부 엔티티 미지원),
경로는 root 아래인지 확인하며, 로그 내용은 실행하지 않는다. `python -I`로 실행할 것.

사용: python -I -m arg.datasets.logchunks --root data/external/logchunks/extracted/LogChunks --out data/real/candidates.jsonl
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\[\d+(?:;\d+)*m")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
TOKEN = re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|[A-Fa-f0-9]{40,}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{5,})\b")
HOME = re.compile(r"/home/travis/build/[^/\s]+/[^/\s]+")

# 후보 선별 규칙: 라벨 → 정규식(소문자 비교). 한 로그가 여러 라벨에 걸리면 모두 기록하고, 사람이 고른다.
RULES = {
    "dependency_conflict": r"eresolve|conflicting dependenc|resolutionimpossible|version conflict|could not resolve dependenc|dependency resolution|incompatible (?:version|peer)|unmet peer|conflict.*(?:version|requires)",
    "compile_error": r"error ts\d+|error\[e\d+\]|syntaxerror|cannot find symbol|compilation (?:error|failed)|undefined reference|undeclared|error: expected|fatal error: .*no such file|\bundefined:|compile error|cannot compile|compileerror|undefined function|parse error|cannot find module|no such module|could not find (?:module|package)|error: could not compile",
    "test_failure": r"assertionerror|expected:<|expected .* but (?:was|got)|\d+ (?:tests? )?failed|failures:|test failed|assertion failed|\bFAIL\b|\*\*\* failed|failure:|failed on line|not ok \d+|minitest::assertion|rspec",
    "image_pull_error": r"manifest unknown|pull access denied|toomanyrequests|pull rate limit|error pulling image|image not found|repository does not exist",
    "oom_killed": r"oomkilled|exit code 137|out of memory|heap out of memory|cannot allocate memory|killed process|javascript heap",
    "missing_secret_or_config": r"is not set|not defined|is required|missing (?:required )?(?:env|environment|config|key|secret)|couldn't find key|no such file or directory.*(?:config|\.env|\.yml|\.json)|undefined variable",
    "network_timeout": r"timed out|timeout|eai_again|failed to resolve|i/o timeout|connection (?:refused|reset|timed)|could not resolve host|network is unreachable|econnreset|etimedout",
    "permission_denied": r"permission denied|eacces|forbidden|access denied|not authorized|unauthorized|denied:|operation not permitted|403",
}
# 정식 라벨 unsupported(#207) 후보 규칙. 폐기·지원 종료·환경이 제공하지 않는 버전·플랫폼·형식 같은 명시적 표현만 잡는다.
RULES["unsupported"] = (r"unsupported|not supported|no longer supported|discontinued|end[- ]of[- ]life|was not found for|"
                        r"schema 1 support is disabled|unknown manifest class|does not support")
RULES_RE = {k: re.compile(v, re.I) for k, v in RULES.items()}


def clean(text: str, max_lines: int = 40, max_chars: int = 3000) -> str:
    """색 코드 제거 → 개인정보·토큰처럼 보이는 문자열 가림 → 길이 제한(앞 40줄·3000자)."""
    text = ANSI.sub("", text).replace("\r", "")
    text = EMAIL.sub("<email>", text)
    text = TOKEN.sub("<redacted-token>", text)
    text = HOME.sub("/home/travis/build/<owner>/<repo>", text)
    lines = [ln.rstrip() for ln in text.strip("\n").split("\n")]
    lines = lines[:max_lines]
    out = "\n".join(lines)
    return out[:max_chars]


def candidates_for(text: str) -> list[str]:
    return [k for k, rx in RULES_RE.items() if rx.search(text)]


def load(root: Path) -> list[dict]:
    root = root.resolve()
    rows: list[dict] = []
    for xml in sorted((root / "build-failure-reason").rglob("*.xml")):
        if root not in xml.resolve().parents:
            continue
        try:
            tree = ET.parse(xml)
        except ET.ParseError as e:
            print(f"skip {xml.name}: {e}", file=sys.stderr)
            continue
        for ex in tree.getroot().findall("Example"):
            log = (ex.findtext("Log") or "").strip()
            chunk = ex.findtext("Chunk") or ""
            if not log or not chunk.strip():
                continue
            parts = log.split("/")
            lang = parts[0]
            repo = parts[1] if len(parts) > 1 else ""
            build_id = Path(log).stem
            text = clean(chunk)
            if len(text) < 40:
                continue
            rows.append(
                {
                    "source": "logchunks",
                    "source_id": f"{repo}#{build_id}",
                    "language": lang,
                    "repo": repo,
                    "keywords": (ex.findtext("Keywords") or "").strip(),
                    "log_category": (ex.findtext("Category") or "").strip(),
                    "evidence": text,
                    "n_lines": text.count("\n") + 1,
                    "candidates": candidates_for(text),
                    "license": "CC BY 4.0 (LogChunks, Zenodo 10.5281/zenodo.3632351)",
                }
            )
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    rows = load(Path(a.root))
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    c = Counter(k for r in rows for k in r["candidates"])
    none = sum(1 for r in rows if not r["candidates"])
    multi = sum(1 for r in rows if len(r["candidates"]) > 1)
    print(f"chunks={len(rows)} no_candidate={none} multi_candidate={multi}")
    for k in RULES:
        print(f"  {k}: {c[k]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
