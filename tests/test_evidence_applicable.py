"""근거(Evidence) 지표가 해당 없는 과제(한 단어 답)에서는 0점이 아니라 '측정 불가'로 둔다(이슈 #146 중 범용 수정).
11/3 실제 실행: 여러 줄 응답의 둘째 줄부터를 인용으로 오인해 evidence_combined=0 이 되고, 기본 정책의 경고 규칙이 가짜로 발동했다. 모델 호출 없음."""
import json
import pathlib

from arg import adapter
from arg.gen import build as gb, spec as gs, synth

BODY = "small\nbecause the number is 12 which is below the threshold\nand also a long explanation"


def _raw(tmp_path, flag):
    case = {"id": "c1", "category": "small", "expected_root_cause": "small", "evidence": "n=12"}
    if flag is not None:
        case["evidence_applicable"] = flag
    cf = tmp_path / "cases.jsonl"
    cf.write_text(json.dumps(case) + "\n", encoding="utf-8")
    call = {"case_id": "c1", "rep": 1, "text": BODY, "label": "small", "category": "small", "prompt_tokens": 50, "completion_tokens": 20,
            "cost_header": None, "latency_ms": 5.0, "judge_scores": {"correctness": {"score": 1.0, "success": True}}}
    cfg = {"cases_file": str(cf), "dataset_id": "t", "n_cases": 1, "model": "m", "prompt": "p", "repeats": 1, "temperature": 0, "max_tokens": 100,
           "judge_model": "none", "agent_price_registered": False, "runner": "deepeval", "run_id": "r", "ref": "head", "created_at": "2026-11-03T00:00:00Z"}
    return {"config": cfg, "calls": [call], "judge_usage": {"calls": 0, "cost": 0.0, "cost_known": True, "prompt_tokens": 0, "completion_tokens": 0}}


def _ev(doc):
    return [m for m in doc["summary"]["metrics"] if m["name"] in ("evidence_rule", "evidence_combined")]


def test_flagged_case_gets_no_evidence_metrics_and_they_are_missing_not_zero(tmp_path):
    doc = adapter.convert(_raw(tmp_path, False), route=False)
    adapter.validate(doc)
    assert not [m for m in _ev(doc) if m["mean"] is not None]
    per_case = [m for c in doc["cases"] for m in c["metrics"] if m["name"] in ("evidence_rule", "evidence_combined")]
    assert per_case and all(m["value"] is None and m["availability"] == "missing" for m in per_case)


def test_unflagged_case_keeps_the_existing_behaviour(tmp_path):
    doc = adapter.convert(_raw(tmp_path, None), route=False)
    per_case = [m for c in doc["cases"] for m in c["metrics"] if m["name"] == "evidence_rule"]
    assert per_case and per_case[0]["value"] is not None             # 플래그가 없으면 예전처럼 근거 점수를 낸다(여기서는 0 에 가까운 값)


def test_spec_built_cases_declare_evidence_not_applicable_but_ci_log_synthesis_does_not(tmp_path):
    spec = gs.load(pathlib.Path(__file__).resolve().parents[1] / "examples" / "generated" / "boj" / "size_edge.yaml")
    res = gb.build(spec)
    assert res["cases"] and all(c["evidence_applicable"] is False for c in res["cases"])
    assert all("evidence_applicable" not in c for c in synth.synthesize(3, 8)["cases"])        # CI 로그 분류는 Evidence 를 요구한다
