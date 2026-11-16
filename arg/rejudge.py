"""Re-score stored agent outputs with another judge model, and measure judge agreement (#187).

`arg run` keeps agent outputs in the raw file (the ARG server does not store response bodies), so judge agreement is
measured on raw files: the same outputs, the same criteria (recommended judge prompt), a different judge model.
Agreement uses the pass/fail threshold of the evidence metric (0.5) — Cohen's kappa and raw agreement — and the mean
absolute score difference. Rule-labelled calls (T1) are skipped: no judge scored them in the original run either.
"""
from __future__ import annotations

import json
import pathlib
import threading

from . import common as ac

THRESHOLD = 0.5


class JudgeFailed(RuntimeError):
    """Every judge call failed (key, quota, model name ...): an agreement of n=0 would look like a result."""


def check_same_inputs(raw: dict, cases_digest: str, judge_prompt_digest: str | None) -> None:
    """Refuse to compare when the judge would not see what the original judge saw: other case contents or another judge prompt."""
    cfg = raw.get("config") or {}
    want = cfg.get("cases_digest")
    if not want or want != cases_digest:
        raise ValueError(f"cases 파일 지문({cases_digest})이 원래 실행의 지문({want})과 다르다: 같은 입력으로 채점한 비교가 아니다")
    orig = (cfg.get("judge_prompt_info") or {}).get("digest")
    if not orig or orig != judge_prompt_digest:
        raise ValueError(f"원래 실행의 판정 프롬프트 지문({orig})이 현재 권장 판정 프롬프트({judge_prompt_digest})와 다르다: "
                         "같은 기준으로 채점한 비교가 아니다")


def _judge_calls(raw: dict) -> list[dict]:
    return [c for c in raw["calls"] if c.get("label_source") != "rule" and c.get("text") is not None]


def original_scores(raw: dict) -> dict[tuple, dict]:
    out = {}
    for c in _judge_calls(raw):
        e = (c.get("judge_scores") or {}).get("evidence") or {}
        if e.get("score") is not None:
            out[(c["case_id"], c["rep"])] = {"score": float(e["score"]), "success": bool(e.get("success"))}
    return out


def rejudge(raw: dict, cases_path: str | pathlib.Path, judge: str, max_input_chars: int | None = None) -> dict:
    """Evidence scores of the raw file's outputs by `judge`. Real model calls (2 per output with GEval)."""
    from deepeval import evaluate
    from deepeval.evaluate.configs import AsyncConfig, CacheConfig, DisplayConfig, ErrorConfig
    from deepeval.metrics import GEval
    from deepeval.models import DeepEvalBaseLLM
    from deepeval.test_case import LLMTestCase, LLMTestCaseParams

    from . import prompts as _prompts
    from .runner import judge_output

    cap = max_input_chars if max_input_chars is not None else int(raw["config"].get("max_input_chars") or ac.DEFAULT_MAX_INPUT_CHARS)
    logs = {}
    for line in pathlib.Path(cases_path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            c = json.loads(line)
            logs[c["id"]] = c.get("evidence", "")
    usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0}
    lock = threading.Lock()

    class Judge(DeepEvalBaseLLM):
        def __init__(self):
            self.model = judge

        def load_model(self):
            return None

        def generate(self, prompt, schema=None):
            r = ac.call_llm(judge, prompt, 0.0, 900, metadata={"trace_name": "arg-rejudge", "tags": ["arg", "rejudge"]})
            with lock:
                usage["calls"] += 1
                usage["prompt_tokens"] += r["prompt_tokens"]
                usage["completion_tokens"] += r["completion_tokens"]
            return judge_output(r, schema, usage, lock)

        async def a_generate(self, prompt, schema=None):
            import asyncio
            return await asyncio.to_thread(self.generate, prompt, schema)

        def get_model_name(self):
            return judge

    calls = _judge_calls(raw)
    missing = [c["case_id"] for c in calls if c["case_id"] not in logs]
    if missing:
        raise ValueError(f"raw 의 케이스가 cases 파일에 없다(다른 데이터셋?): {sorted(set(missing))[:5]}")
    jset = _prompts.resolve_judge()
    check_same_inputs(raw, ac.cases_digest(cases_path), jset.info().get("digest"))
    metric = GEval(name="evidence", criteria=jset.evidence.text,
                   evaluation_params=[LLMTestCaseParams.INPUT, LLMTestCaseParams.ACTUAL_OUTPUT], model=Judge(), threshold=THRESHOLD,
                   async_mode=True)
    tcs = [LLMTestCase(name=f"{c['case_id']}#r{c['rep']}", input=ac.cap_input(logs[c["case_id"]], cap)[0], actual_output=c["text"])
           for c in calls]
    res = evaluate(test_cases=tcs, metrics=[metric], async_config=AsyncConfig(run_async=True, max_concurrent=6),
                   display_config=DisplayConfig(show_indicator=False, print_results=False),
                   cache_config=CacheConfig(write_cache=False, use_cache=False), error_config=ErrorConfig(ignore_errors=True))
    scores = {}
    for tr in res.test_results:
        cid, rep = tr.name.rsplit("#r", 1)
        m = tr.metrics_data[0] if tr.metrics_data else None
        scores[f"{cid}#r{rep}"] = {"score": m.score if m else None, "success": bool(m.success) if m and m.score is not None else None,
                                   "error": (m.error if m else "no result")}
    if scores and all(v["score"] is None for v in scores.values()):
        first = next((v["error"] for v in scores.values() if v["error"]), "unknown")
        raise JudgeFailed(f"모든 판정 호출이 실패했다({len(scores)}건). 첫 오류: {str(first)[:200]}")
    return {"judge": judge, "source_run": raw["config"].get("run_id"), "original_judge": raw["config"].get("judge_model"),
            "cases_digest": raw["config"].get("cases_digest"), "usage": usage, "scores": scores}


def _as_map(doc: dict) -> dict[tuple, dict]:
    if "scores" in doc:                         # rejudge output
        return {tuple((k.rsplit("#r", 1)[0], int(k.rsplit("#r", 1)[1]))): v for k, v in doc["scores"].items() if v.get("score") is not None}
    return original_scores(doc)                 # raw file of arg run


def cohen_kappa(a: list[bool], b: list[bool]) -> float | None:
    n = len(a)
    if n == 0:
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return None if pe == 1 else (po - pe) / (1 - pe)


def agreement(x: dict, y: dict) -> dict:
    """Agreement between two judges' evidence scores on the same outputs (raw file or rejudge output on each side)."""
    a, b = _as_map(x), _as_map(y)
    keys = sorted(set(a) & set(b))
    sa, sb = [a[k]["score"] >= THRESHOLD for k in keys], [b[k]["score"] >= THRESHOLD for k in keys]
    n = len(keys)
    return {"n": n, "only_left": len(set(a) - set(b)), "only_right": len(set(b) - set(a)),
            "agreement": (sum(p == q for p, q in zip(sa, sb)) / n) if n else None,
            "kappa": cohen_kappa(sa, sb),
            "mean_abs_score_diff": (sum(abs(a[k]["score"] - b[k]["score"]) for k in keys) / n) if n else None,
            "left_pass_rate": (sum(sa) / n) if n else None, "right_pass_rate": (sum(sb) / n) if n else None,
            "disagreements": [f"{k[0]}#r{k[1]}" for k, p, q in zip(keys, sa, sb) if p != q][:20]}
