"""명세 -> 케이스 파일 만들기. 기존 평가 실행기가 그대로 읽는 형식(id, category, expected_root_cause, evidence)으로 쓴다.
출력(out_dir): <name>.jsonl, labels.json(같은 폴더, 실행기가 이 이름을 찾는다), <name>.meta.json(명세 지문·시드·분포·검증 결과)."""
from __future__ import annotations

import json
import pathlib

from . import generator, oracle
from .spec import Spec, SpecError


def build(spec: Spec, allow_exec: bool = False) -> dict:
    gen = generator.generate_inputs(spec)
    inputs = [g["input"] for g in gen]
    orc = oracle.make_oracle(spec.oracle, allow_exec)
    outputs = orc.batch(inputs)
    alt = oracle.make_oracle(spec.oracle_alt, allow_exec).batch(inputs) if spec.oracle_alt else None
    known = orc.batch([k["input"] for k in spec.known]) if spec.known else None
    report = oracle.verify(spec, inputs, outputs, alt, known)
    cases = []
    for g, out in zip(gen, outputs):
        label = oracle.to_label(out)
        cases.append({"id": f"gen_{spec.name}_{g['index']:05d}", "category": label, "expected_root_cause": label,
                      "evidence": generator.render(spec, g["input"]), "input": g["input"], "mode": g["mode"],
                      "source": "generated", "ambiguous": False, "environment_sensitive": False, "status": "generated",
                      "evidence_applicable": False,          # 한 단어 답 과제: 근거(Evidence) 지표가 해당 없다(여러 줄 응답을 인용으로 오인해 0점을 주던 것을 막는다)
                      "generator": {"spec": spec.name, "spec_digest": spec.digest, "seed": spec.seed, "index": g["index"],
                                    "version": generator.GEN_VERSION}})
    labels = list(spec.labels) if spec.labels is not None else sorted({c["expected_root_cause"] for c in cases})
    dist: dict[str, int] = {}
    for c in cases:
        dist[c["expected_root_cause"]] = dist.get(c["expected_root_cause"], 0) + 1
    meta = {"name": spec.name, "spec_digest": spec.digest, "seed": spec.seed, "count": len(cases),
            "generator_version": generator.GEN_VERSION, "columns": len(spec.columns), "label_distribution": dist,
            "modes": {m: sum(1 for c in cases if c["mode"] == m) for m in ("random", "edge")},
            "oracle_kind": (spec.oracle or {}).get("kind"), "verification": report,
            "note": "합성 데이터: 정답은 오라클이 확정한 값이며 실제 업무 분포를 대표하지 않는다."}
    return {"cases": cases, "labels": labels, "meta": meta, "report": report}


def write(result: dict, out_dir, name: str) -> pathlib.Path:
    if not result["report"]["ok"]:
        raise SpecError("자동 검증에 실패해 케이스 파일을 쓰지 않는다: " +
                        "; ".join(f["detail"] for f in result["report"]["failures"][:3]))
    d = pathlib.Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{name}.jsonl"
    p.write_text("".join(json.dumps(c, ensure_ascii=False, sort_keys=True) + "\n" for c in result["cases"]), encoding="utf-8")
    (d / "labels.json").write_text(json.dumps(result["labels"], ensure_ascii=False), encoding="utf-8")
    (d / f"{name}.meta.json").write_text(json.dumps(result["meta"], ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    return p
