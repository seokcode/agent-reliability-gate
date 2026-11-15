"""재채점(rejudge, #209): 저장된 원본(raw)의 응답을 새 케이스 파일(정답·accept·라벨 집합)로 **모델 호출 없이** 다시 채점한다.

왜: 정답을 고치거나(근거 검색 결과 반영, 라벨 규약 변경) 정답이 여럿인 케이스(accept)를 더할 때마다 모델을 다시 부르면 비용·시간이 들고
모델의 비결정성까지 섞인다. 같은 응답을 새 정답으로 다시 채점하면 정답 정의가 바뀐 효과만 보인다(백준의 rejudge).

하는 일(규칙 지표만 다시 계산한다):
- 응답 텍스트를 새 라벨 집합으로 다시 파싱한다(새 라벨이 생겼거나 사라진 경우).
- `correctness` 를 새 expected_root_cause 또는 accept 중 하나와의 일치로 다시 계산한다.
- Evidence(LLM 판정) 점수 등 다른 점수는 그대로 둔다(응답이 같으므로 근거 판정도 같다. 단 입력 케이스의 evidence 가 바뀌었다면 이 점수는 낡은 것이므로 evidence_changed 로 알린다).
새 케이스 파일에 없는 케이스의 호출은 버리고, 새 파일에만 있는 케이스는 '평가되지 않음'으로 보고한다. 새 지문과 rescored_from 을 config 에 남긴다."""
from __future__ import annotations

import copy
import json
import pathlib
import time

from . import common as ac


def rescore(raw: dict, cases_path) -> tuple[dict, dict]:
    """(새 raw, 보고) 를 돌려준다. 원본 raw 는 바꾸지 않는다."""
    from .runner import load_cases, load_labels   # runner 는 deepeval 을 import 하지 않는 함수만 쓴다
    cases = load_cases(cases_path)
    labels = load_labels(cases_path)
    bad = [(c["id"], a) for c in cases for a in (c.get("accept") or []) if a not in labels]
    if bad:
        raise ValueError(f"accept 의 라벨이 labels.json 에 없다: {bad[:5]}")
    by_id = {c["id"]: c for c in cases}
    out = copy.deepcopy(raw)
    old_cfg = raw["config"]
    kept, dropped, changed, evidence_changed = [], set(), 0, 0
    old_rows = {}
    if pathlib.Path(old_cfg["cases_file"]).exists():
        for ln in pathlib.Path(old_cfg["cases_file"]).read_text(encoding="utf-8").splitlines():
            if ln.strip():
                r = json.loads(ln)
                old_rows[r["id"]] = r
    for c in out["calls"]:
        case = by_id.get(c["case_id"])
        if case is None:
            dropped.add(c["case_id"])
            continue
        label, evid, mode = ac.parse_label_ex(c.get("text") or "", labels)
        acc = ac.accepted_labels(case)
        ok = label in acc
        old_ok = bool((c.get("judge_scores") or {}).get("correctness", {}).get("success"))
        changed += ok != old_ok
        extra = sorted(acc - {(case.get("expected_root_cause") or "").strip()})
        c["label"], c["label_mode"], c["evidence_text"] = label, mode, evid
        c["category"] = case.get("category")
        js = c.setdefault("judge_scores", {})
        js["correctness"] = {"score": 1.0 if ok else 0.0, "success": ok,
                             "reason": f"pred={label!r} expected={case.get('expected_root_cause')!r}" + (f" accept={extra}" if extra else ""), "error": None}
        if old_rows.get(c["case_id"], {}).get("evidence") not in (None, case.get("evidence")):
            evidence_changed += 1
        kept.append(c)
    out["calls"] = kept
    seen = {c["case_id"] for c in kept}
    cfg = out["config"]
    cfg.update(cases_file=str(cases_path), cases_digest=ac.cases_digest(cases_path), dataset_id=pathlib.Path(cases_path).stem, n_cases=len(seen),
               rescored_from={"cases_digest": old_cfg.get("cases_digest"), "cases_file": old_cfg.get("cases_file"),
                              "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    report = {"calls_kept": len(kept), "calls_dropped": len([1 for c in raw["calls"] if c["case_id"] in dropped]), "dropped_cases": sorted(dropped),
              "not_evaluated_cases": sorted(set(by_id) - seen), "verdict_changed": changed, "evidence_changed_calls": evidence_changed,
              "new_digest": cfg["cases_digest"], "old_digest": old_cfg.get("cases_digest")}
    return out, report
