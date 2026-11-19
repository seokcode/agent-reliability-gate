"""PR 게이트용 실데이터 후보 만들기: LogChunks(CC BY 4.0) 실제 CI 실패 로그 중 잠정 라벨 신뢰도가 높은 건을 저장소용 케이스 파일로 옮긴다.

입력: `data/real/labeled_lc2.json` 형식(LogChunks 에서 실패 구간만 뽑고 한 라벨러가 임시 라벨을 붙인 파일, 저장소 밖). 출력: `data/ci/real/`.
- **라벨은 잠정이다**(라벨러 한 명, 사람 확정 아님). 서버 데이터셋으로 승인하기 전에 사람 검토가 필요하다.
- 라이선스: LogChunks, Brandt et al., Zenodo 10.5281/zenodo.3632351, CC BY 4.0. 출처 표기는 `data/ci/real/SOURCES.md` 에 있다.
- 저장 전에 이메일·토큰 형태 문자열을 가린다(`arg.github_app.logs.mask`).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from arg.github_app.logs import mask  # noqa: E402

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
LEGACY = {"network_timeout": "network_error"}
# CI 게이트가 평가하는 프롬프트(`data/ci/prompts/ci_full.txt`)가 고를 수 있는 8개 라벨. 이 밖의 라벨(예: other)은 그 프롬프트가 답할 수 없어 게이트 세트에서 뺀다.
# 프롬프트는 예전 이름 network_timeout 을 쓰므로 현재 이름 network_error 를 그 이름으로 되돌려 적는다.
GATE_LABELS = ["dependency_conflict", "compile_error", "test_failure", "image_pull_error", "oom_killed", "missing_secret_or_config",
               "network_timeout", "permission_denied"]
TO_PROMPT_NAME = {"network_error": "network_timeout"}
OUT = ROOT / "data" / "ci" / "real"


def build(rows: list[dict], min_conf: str = "high") -> list[dict]:
    out, seen = [], set()
    for r in rows:
        if r.get("confidence") != min_conf:
            continue
        label = LEGACY.get(r["label"], r["label"])
        cid = "lc-" + hashlib.sha256(str(r["source_id"]).encode()).hexdigest()[:12]
        if cid in seen:
            continue
        seen.add(cid)
        ev = EMAIL.sub("[EMAIL]", mask(r["evidence"]))
        out.append({"id": cid, "category": label, "expected_root_cause": label, "evidence": ev, "source": "logchunks",
                    "source_id": r["source_id"], "repo": r.get("repo"), "license": "CC BY 4.0", "ambiguous": False,
                    "status": "provisional", "labeled_by": "single-labeler (model-assisted, not human-confirmed)"})
    return sorted(out, key=lambda c: c["id"])


def gate_rows(cases: list[dict]) -> list[dict]:
    """83건 후보에서 CI 프롬프트의 8개 라벨에 해당하는 건만 골라 프롬프트가 쓰는 라벨 이름으로 맞춘다."""
    out = []
    for c in cases:
        lab = TO_PROMPT_NAME.get(c["expected_root_cause"], c["expected_root_cause"])
        if lab in GATE_LABELS:
            out.append({**c, "category": lab, "expected_root_cause": lab})
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--src", required=True); ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    rows = json.loads(pathlib.Path(a.src).read_text(encoding="utf-8"))
    cases = build(rows)
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "pr_gate_real_cases.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases), encoding="utf-8")
    labels = sorted({c["expected_root_cause"] for c in cases})
    (out / "labels.json").write_text(json.dumps(labels, ensure_ascii=False), encoding="utf-8")
    print(f"{len(cases)}건, 라벨 {labels}")
    g = out / "gate"
    g.mkdir(parents=True, exist_ok=True)
    rows = gate_rows(cases)
    (g / "cases.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in rows), encoding="utf-8")
    (g / "labels.json").write_text((ROOT / "data" / "ci" / "labels.json").read_text(encoding="utf-8"), encoding="utf-8")
    from collections import Counter
    print(f"게이트 세트 {len(rows)}건: {dict(Counter(c['expected_root_cause'] for c in rows))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
