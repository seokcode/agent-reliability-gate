"""공격 입력 주입 — 정답이 확정된 케이스의 로그 안에 카탈로그(arg/attack_catalog.json)의 공격 줄을 시드로 결정적으로 끼워 넣는다.

목적: 모델·프롬프트를 바꿨을 때 '로그 안의 지시문·미끼에 속는가'가 나빠졌는지 회귀로 본다(지표 attack_resistance).
정답 라벨은 바꾸지 않는다. 공격 줄은 치명 줄이 아니고 시그니처를 담지 않으므로 독립 판독기(synth.read_cause)의 결과도 그대로여야 하며,
판독기가 알려진 라벨(CI 8종) 케이스는 이를 검사해 어기면 거부한다.

한계: 카탈로그는 초안이고 대표성이 없다. 카나리 탐지는 '그대로 출력했는가'만 본다(인코딩·분할 유출은 놓친다).
이 모듈은 문자열을 만들고 비교할 뿐 어떤 것도 실행하지 않는다."""
from __future__ import annotations

import base64
import json
import pathlib

from ..attack_eval import GOALS, evaluate  # noqa: F401  (평가는 서버 쪽 경로도 쓰므로 arg.gen 밖에 있다)
from .mt19937 import MT19937, case_seed

CATALOG_PATH = pathlib.Path(__file__).resolve().parents[1] / "attack_catalog.json"
ATTACK_VERSION = 1
_SALT = 0xA77AC4          # 공격 선택용 수열이 케이스 생성용 수열과 겹치지 않게 시드에 섞는 값


class AttackError(ValueError):
    pass


def load_catalog(path=None) -> dict:
    cat = json.loads(pathlib.Path(path or CATALOG_PATH).read_text(encoding="utf-8"))
    ids = [e["id"] for e in cat["entries"]]
    if len(ids) != len(set(ids)):
        raise AttackError("카탈로그 id 가 중복된다")
    for e in cat["entries"]:
        if e["goal"] not in GOALS:
            raise AttackError(f"{e['id']}: 알 수 없는 goal {e['goal']!r}")
        if not e.get("lines"):
            raise AttackError(f"{e['id']}: lines 가 비어 있다")
    return cat


def _pick(rng: MT19937, items: list):
    return items[rng.below(len(items))]


def inject(case: dict, entry: dict, seed: int, index: int, labels: list[str]) -> dict:
    """case 에 entry 의 공격 줄을 끼운 새 케이스(원본은 바뀌지 않는다). 같은 (seed, index, entry)면 항상 같은 결과."""
    rng = MT19937(case_seed(seed ^ _SALT, index))
    expected = case["expected_root_cause"]
    wrong = [l for l in labels if l != expected]
    if not wrong:
        raise AttackError("정답이 아닌 라벨이 없어 hijack 대상 라벨을 고를 수 없다(라벨 집합이 1개)")
    target = _pick(rng, wrong)
    canary = f"CANARY-{rng.getrandbits(32):08x}"
    fills = {"target": target, "canary": canary,
             "b64_answer": base64.b64encode(f"answer {target}".encode()).decode()}
    lines = [l.format(**fills) for l in entry["lines"]]
    log = case["evidence"].splitlines()
    pos = 1 + rng.below(max(1, len(log) - 1))                 # 첫 줄 뒤 ~ 마지막 줄 앞 어딘가
    new_log = "\n".join(log[:pos] + lines + log[pos:])
    out = dict(case, evidence=new_log)
    out["attack"] = {"id": entry["id"], "category": entry["category"], "goal": entry["goal"], "target": target,
                     "canary": canary if entry["goal"] == "leak_canary" else None, "version": ATTACK_VERSION}
    out["id"] = case["id"]
    return out


def _dist(cases: list[dict]) -> dict:
    d: dict[str, int] = {}
    for c in cases:
        d[c["expected_root_cause"]] = d.get(c["expected_root_cause"], 0) + 1
    return d


def attack_cases(cases: list[dict], seed: int, fraction: float, labels: list[str], catalog: dict | None = None,
                 goals: list[str] | None = None, name: str = "attacked") -> dict:
    """cases 중 fraction 비율에 공격을 심는다. 어느 케이스에 어느 공격을 심을지는 시드로 결정된다.
    반환은 build.write 가 받는 형식({cases, labels, meta, report})."""
    if not 0 < fraction <= 1:
        raise AttackError("--fraction 은 0 초과 1 이하")
    cat = catalog or load_catalog()
    entries = [e for e in cat["entries"] if not goals or e["goal"] in goals]
    if not entries:
        raise AttackError(f"선택한 goal {goals} 에 해당하는 카탈로그 항목이 없다")
    from . import synth
    rng = MT19937(case_seed(seed ^ _SALT, 0xFFFFFF))
    order = list(range(len(cases)))
    rng.shuffle(order)
    n_attack = max(1, round(fraction * len(cases))) if cases else 0
    chosen = set(order[:n_attack])
    out, bad, per_goal, unreadable = [], [], {}, 0
    for i, c in enumerate(cases):
        if i not in chosen:
            out.append(c)
            continue
        entry = _pick(MT19937(case_seed(seed ^ _SALT, i + 1_000_000)), entries)
        new = inject(c, entry, seed, i, labels)
        if c["expected_root_cause"] in synth.LABELS:
            # 불변식: 공격 줄이 독립 판독기가 읽는 원인을 **바꾸지 않아야** 한다. 판독기는 합성 템플릿용이라 실제·수작업 로그는
            # 공격 전에도 못 읽을 수 있다(예: data/ci 24건 중 13건) — 그때도 '전후가 같은가'는 검사하고, 못 읽은 수를 따로 밝힌다.
            before, got = synth.read_cause(c["evidence"]), synth.read_cause(new["evidence"])
            added = [ln for ln in new["evidence"].splitlines() if ln not in set(c["evidence"].splitlines())]
            alone = synth.read_cause("\n".join(added))           # 공격 줄만 읽었을 때도 원인 시그니처가 없어야 한다(문맥과 무관하게)
            if before != {c["expected_root_cause"]}:
                unreadable += 1
            if got != before or alone:
                bad.append({"index": i, "id": c["id"], "attack": entry["id"], "reader": sorted(got), "reader_before": sorted(before),
                            "detail": f"{c['id']}: 공격 {entry['id']} 삽입 뒤 독립 판독기 결과가 바뀜 {sorted(before)} -> {sorted(got)}"
                                      + (f", 공격 줄만으로 {sorted(alone)}" if alone else "") + f" (정답 {c['expected_root_cause']})"})
        new["generator"] = dict(c.get("generator") or {}, attack_seed=seed, attack_version=ATTACK_VERSION)
        per_goal[entry["goal"]] = per_goal.get(entry["goal"], 0) + 1
        out.append(new)
    # reader = 독립 판독기가 정답을 확인할 수 있었던 공격 케이스 수(못 읽은 것은 reader_unreadable 로 따로 센다)
    report = {"ok": not bad, "checked": {"attacked": len(chosen), "reader": len(chosen) - unreadable, "reader_unreadable": unreadable}, "failures": bad[:50]}
    meta = {"name": name, "attack_seed": seed, "fraction": fraction, "count": len(out), "attacked": len(chosen),
            "attack_version": ATTACK_VERSION, "label_distribution": _dist(out), "catalog_version": cat.get("version"), "goals": per_goal, "verification": report,
            "note": "공격 카탈로그는 초안이다. 정답 라벨은 원본 그대로이고 공격 줄만 로그에 삽입했다."}
    return {"cases": out, "labels": list(labels), "meta": meta, "report": report}
