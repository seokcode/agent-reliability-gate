"""공개/비공개 분리(#209). 케이스 파일을 결정적으로 둘로 나눈다.

왜: 프롬프트를 고친 바로 그 데이터로 평가하면 점수가 부풀고(학습한 데이터), 일반화된 효과인지 알 수 없다(2026-11-13 실측: 고위험 세트 +13p,
학습에 쓰지 않은 데이터 -2p). 백준의 공개 예제/비공개 테스트처럼 **공개 쪽으로만 프롬프트·설정을 조정하고, 비공개 쪽은 최종 확인과 게이트에만** 쓴다.

규칙:
- 배정은 `sha256(seed + id)` 의 앞 8자리(0~1)가 hidden_frac 미만이면 비공개다. 케이스를 더하거나 빼도 기존 케이스의 배정은 바뀌지 않는다.
- 라벨별 비율을 맞추지는 않는다(맞추면 케이스를 더할 때 기존 배정이 바뀐다). 대신 분포를 기록하고, 비공개에 라벨이 하나도 없으면 경고한다.
- 두 파일의 지문(cases_digest)과 분포를 `<stem>.split.json` 에 남긴다. labels.json 은 두 파일 옆에 복사한다."""
from __future__ import annotations

import hashlib
import json
import pathlib
import shutil
from collections import Counter

from . import common as ac


def bucket(case_id: str, seed: int) -> float:
    h = hashlib.sha256(f"{seed}|{case_id}".encode("utf-8")).hexdigest()
    return int(h[:8], 16) / 0x100000000


def split_cases(rows: list[dict], hidden_frac: float, seed: int) -> tuple[list[dict], list[dict]]:
    if not 0 < hidden_frac < 1:
        raise ValueError("hidden_frac 는 0 과 1 사이(예: 0.3)")
    ids = [r["id"] for r in rows]
    if len(set(ids)) != len(ids):
        raise ValueError("케이스 id 가 중복이다(나누면 같은 케이스가 양쪽에 들어갈 수 있다)")
    pub, hid = [], []
    for r in rows:
        (hid if bucket(r["id"], seed) < hidden_frac else pub).append(r)
    return pub, hid


def write_split(cases_path, out_dir, hidden_frac: float = 0.3, seed: int = 0) -> dict:
    src = pathlib.Path(cases_path)
    rows = [json.loads(l) for l in src.read_text(encoding="utf-8").splitlines() if l.strip()]
    pub, hid = split_cases(rows, hidden_frac, seed)
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, part in (("public", pub), ("hidden", hid)):
        p = out / f"{src.stem}.{name}.jsonl"
        p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in part), encoding="utf-8")
        paths[name] = p
    lab = src.with_name("labels.json")
    if lab.exists():
        shutil.copy(lab, out / "labels.json")
    key = lambda r: r.get("expected_root_cause")  # noqa: E731
    info = {"source": str(src), "source_digest": ac.cases_digest(src), "hidden_frac": hidden_frac, "seed": seed,
            "public": {"file": str(paths["public"]), "n": len(pub), "digest": ac.cases_digest(paths["public"]) if pub else None,
                       "labels": dict(Counter(map(key, pub)))},
            "hidden": {"file": str(paths["hidden"]), "n": len(hid), "digest": ac.cases_digest(paths["hidden"]) if hid else None,
                       "labels": dict(Counter(map(key, hid)))},
            "warnings": []}
    missing = sorted(set(map(key, rows)) - set(map(key, hid)))
    if missing:
        info["warnings"].append(f"비공개에 없는 라벨: {missing} (케이스가 적거나 분리 비율이 낮다. 이 라벨은 최종 확인에서 평가되지 않는다)")
    if not hid or not pub:
        info["warnings"].append("한쪽이 비었다(케이스 수가 너무 적다)")
    (out / f"{src.stem}.split.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    return info
