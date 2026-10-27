"""중립화(#81): judge 점수 dict 키가 deepeval -> judge_scores 로 바뀌어도,
예전에 저장된 raw.json(구 'deepeval' 키)을 convert 가 그대로 읽어야 한다(조용한 데이터 손실 방지)."""
from __future__ import annotations

from arg import adapter


def _raw(score_key: str):
    """score_key 에 judge 점수를 담은 최소 raw. 신/구 키를 바꿔 끼워 테스트한다."""
    call = {
        "case_id": "c1", "rep": 0, "gen_name": "gen-c1", "text": "oom_killed",
        "latency_ms": 100, "cost_header": None, "category": "infra",
        "prompt_tokens": 10, "completion_tokens": 5, "label": "oom_killed",
        score_key: {"correctness": {"score": 1.0}, "evidence": {"score": 0.8}},
    }
    return {
        "config": {"ref": "base", "cases_file": "x", "cases_digest": "d", "dataset_id": "ci",
                   "model": "m", "prompt": "p", "prompt_id": "p", "repeats": 1, "n_cases": 1,
                   "judge_model": "judge", "runner": "deepeval", "max_tokens": 120, "temperature": 0.0,
                   "agent_price_registered": False, "created_at": "2026-10-27T00:00:00Z", "run_id": "r1"},
        "calls": [call],
        "judge_usage": {"calls": 1, "cost": 0.0, "cost_known": True},
    }


def _correctness(doc):
    m = [x for x in doc["cases"][0]["metrics"] if x["name"] == "correctness"][0]
    return m["value"]


def test_new_judge_scores_key_is_read():
    assert _correctness(adapter.convert(_raw("judge_scores"), "base", "r1")) == 1.0


def test_old_deepeval_key_still_read_as_fallback():
    # 예전 raw.json 에는 'deepeval' 키가 들어 있다 — 여전히 점수가 살아 있어야 한다.
    assert _correctness(adapter.convert(_raw("deepeval"), "base", "r1")) == 1.0
