"""LogSage 벤치마크(GitHub Actions 실패 로그 + 사람이 표시한 실패 구간) -> ARG 근거(Evidence) 평가 케이스 변환.

출처: LogSage (arXiv 2506.03691), 저장소 github.com/ByteLuo1029/dataset. **라이선스 표기가 없다** -> 내부 평가용으로만 쓰고 원문을 저장소에 넣거나 재배포하지 않는다.
(data/external/ 은 git 제외.) 저장소 README 는 "논문 발표 후 공개 예정"이라 적고 있어 공개 범위가 바뀔 수 있다.

데이터 형태: `<repo>/pair_N/fail/content.txt`(실패 실행의 실패 단계 로그), `label.json`(JSON 줄 = {start, end} 1-기준 줄 범위), 같은 쌍의 성공 실행.
쓸 수 있는 것: 이 데이터에는 **원인 분류 라벨이 없다**(우리 8종 라벨과 무관). 줄 범위로 "모델이 실패 근거를 맞는 위치에서 인용했는가"만 잴 수 있다.
라벨 범위가 거칠다: 250건 중 중앙값 131줄, 20줄 이하는 53건 -> 기본으로 좁은 범위(`--max-span`, 기본 40줄)만 남긴다.

안전: 내려받은 데이터는 신뢰할 수 없는 입력 — 파일은 읽기만 하고 실행하지 않으며 경로는 root 아래인지 확인한다. 이메일·토큰 형태·홈 경로는 가린다.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\[\d+(?:;\d+)*m")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
TOKEN = re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|[A-Fa-f0-9]{40,}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{5,})\b")
TS = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ")


def scrub(line: str) -> str:
    return TOKEN.sub("[TOKEN]", EMAIL.sub("[EMAIL]", ANSI.sub("", TS.sub("", line))))


def _inside(root: Path, p: Path) -> bool:
    try:
        p.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def convert(root: str | Path, max_span: int = 40, context: int = 60, max_lines: int = 160) -> tuple[list[dict], dict]:
    """root 는 `.../experiment_dataset`. 반환: (케이스 목록, 통계). 케이스의 `log` 는 실패 구간 앞 `context` 줄 + 구간 + 뒤 10줄(최대 max_lines)."""
    root = Path(root)
    cases, st = [], {"pairs": 0, "kept": 0, "skipped_wide": 0, "skipped_unreadable": 0}
    for lab in sorted(root.glob("*/pair_*/fail/label.json")):
        st["pairs"] += 1
        if not _inside(root, lab):
            st["skipped_unreadable"] += 1
            continue
        try:
            rng = json.loads(lab.read_text(encoding="utf-8", errors="replace").splitlines()[0])
            lines = (lab.parent / "content.txt").read_text(encoding="utf-8", errors="replace").splitlines()
            s, e = int(rng["start"]), int(rng["end"])
        except (OSError, ValueError, KeyError, IndexError):
            st["skipped_unreadable"] += 1
            continue
        if not (1 <= s <= e <= len(lines)):
            st["skipped_unreadable"] += 1
            continue
        if e - s + 1 > max_span:
            st["skipped_wide"] += 1
            continue
        lo, hi = max(0, s - 1 - context), min(len(lines), e + 10)
        if hi - lo > max_lines:
            lo = hi - max_lines
        window = [scrub(x) for x in lines[lo:hi]]
        ev = [scrub(x) for x in lines[s - 1:e] if x.strip()]
        cid = f"logsage-{lab.parents[2].name}-{lab.parents[1].name}"
        cases.append({"id": cid, "log": "\n".join(window), "expected_evidence": ev, "evidence_lines": [s - lo, e - lo],
                      "source": "LogSage arXiv:2506.03691", "license": "unspecified-internal-use-only", "label_status": "human-region-only"})
        st["kept"] += 1
    return cases, st


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--max-span", type=int, default=40)
    a = ap.parse_args(argv)
    cases, st = convert(a.root, a.max_span)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases), encoding="utf-8")
    print(f"wrote {a.out}: {st}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
