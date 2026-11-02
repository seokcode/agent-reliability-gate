"""정답 라벨이 붙은 케이스 파일(JSONL) 가져오기 — 코드는 받지 않고 데이터만 받는다.
한 줄 = 한 케이스. 받는 키: id(선택), evidence 또는 input(글 또는 컬럼 dict), label | expected_root_cause | expected.
검증: 줄당 1MB, 최대 10만 건, id 중복·빈 라벨·빈 입력 거부, 라벨이 닫힌 집합(labels)에 있어야 함(주어졌을 때).
가져온 데이터의 정답은 **외부에서 온 라벨**이며 ARG 가 검증하지 않았다(source=imported 로 표시)."""
from __future__ import annotations

import json
import pathlib

from .spec import SpecError

MAX_ROWS = 100_000
MAX_LINE = 1_000_000


def _text(row) -> str | None:
    if isinstance(row.get("evidence"), str):
        return row["evidence"]
    inp = row.get("input")
    if isinstance(inp, str):
        return inp
    if isinstance(inp, dict):
        return "\n".join(f"{k}: {v}" for k, v in inp.items())
    return None


def import_jsonl(path, name: str, labels: list[str] | None = None) -> dict:
    p = pathlib.Path(path)
    cases, ids, errors = [], set(), []
    with p.open("r", encoding="utf-8") as f:
        for ln, line in enumerate(f, 1):
            if not line.strip():
                continue
            if len(line) > MAX_LINE:
                errors.append(f"{ln}번 줄: 1MB 초과")
                continue
            if len(cases) >= MAX_ROWS:
                errors.append(f"{MAX_ROWS}건을 넘는 줄은 무시했다")
                break
            try:
                row = json.loads(line)
            except json.JSONDecodeError as e:
                errors.append(f"{ln}번 줄: JSON 오류 {e.msg}")
                continue
            if not isinstance(row, dict):
                errors.append(f"{ln}번 줄: 객체가 아니다")
                continue
            label = next((row[k] for k in ("label", "expected_root_cause", "expected") if k in row), None)
            text = _text(row)
            if not isinstance(label, str) or not label.strip():
                errors.append(f"{ln}번 줄: 라벨이 없거나 문자열이 아니다")
                continue
            if not text or not text.strip():
                errors.append(f"{ln}번 줄: 입력(evidence/input)이 없다")
                continue
            cid = str(row.get("id") or f"imp_{name}_{len(cases):05d}")
            if cid in ids:
                errors.append(f"{ln}번 줄: id 중복 {cid}")
                continue
            if labels is not None and label not in labels:
                errors.append(f"{ln}번 줄: 라벨 {label!r} 가 닫힌 집합 밖이다")
                continue
            ids.add(cid)
            cases.append({"id": cid, "category": label, "expected_root_cause": label, "evidence": text,
                          "source": "imported", "ambiguous": False, "environment_sensitive": False, "status": "imported"})
    if errors:
        raise SpecError(f"가져오기 실패: 오류 {len(errors)}건. 처음 5건: " + " | ".join(errors[:5]))
    if not cases:
        raise SpecError("가져올 케이스가 없다")
    dist: dict[str, int] = {}
    for c in cases:
        dist[c["expected_root_cause"]] = dist.get(c["expected_root_cause"], 0) + 1
    warns = []
    if len(cases) < 20:
        warns.append("케이스가 20건 미만이라 판정 근거로 약하다")
    if len(dist) < 2:
        warns.append("라벨이 한 종류뿐이다")
    return {"cases": cases, "labels": list(labels) if labels is not None else sorted(dist),
            "meta": {"name": name, "source_file": p.name, "count": len(cases), "label_distribution": dist,
                     "warnings": warns, "note": "외부 라벨: ARG 가 정답을 검증하지 않았다."},
            "report": {"ok": True, "checked": {"cases": len(cases)}, "failures": []}}
