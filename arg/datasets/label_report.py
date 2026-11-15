"""라벨링 통계 요약(리포트 초안용). 입력: 라벨이 붙은 JSON 파일들(여러 개).

각 행: {source, source_id, repo, language?, evidence, license, label, confidence, labeler}
출력: 라벨 분포, 출처별 분포, low-confidence 비율·목록, 중복 제거 수를 마크다운 표로 stdout에 낸다.
사람이 읽는 리포트(docs/real-labeling-report.md)는 이 출력에 해석과 한계를 덧붙여 쓴다.

사용: python -I arg/datasets/label_report.py data/real/labeled_*.json
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

LABELS = ["dependency_conflict", "compile_error", "test_failure", "image_pull_error",
          "oom_killed", "missing_secret_or_config", "network_error", "permission_denied", "unsupported", "build_error", "not_found", "rate_exceeded", "other",
          "unspecified_failure"]


def main(paths: list[str]) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    rows, seen = [], set()
    for p in paths:
        for r in json.loads(Path(p).read_text(encoding="utf-8")):
            key = r["evidence"][:140]
            if key in seen:
                continue
            seen.add(key)
            rows.append(r)
    by_src = defaultdict(Counter)
    for r in rows:
        by_src[r["source"]][r["label"]] += 1
    tot = Counter(r["label"] for r in rows)
    low = [r for r in rows if r.get("confidence") == "low"]
    print(f"총 {len(rows)}건(중복 제거 후), low-confidence {len(low)}건({len(low) / max(len(rows), 1):.0%})\n")
    print("| 라벨 | 전체 | " + " | ".join(by_src) + " | low |")
    print("|---|---|" + "---|" * (len(by_src) + 1))
    for lab in LABELS:
        lows = sum(1 for r in low if r["label"] == lab)
        print(f"| {lab} | {tot[lab]} | " + " | ".join(str(by_src[s][lab]) for s in by_src) + f" | {lows} |")
    print("\nlow-confidence 목록(출처#id, 라벨):")
    for r in low:
        print(f"- {r['source_id']} → {r['label']}")


if __name__ == "__main__":
    main(sys.argv[1:])
