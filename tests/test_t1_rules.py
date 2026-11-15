"""결정적 1차 규칙(T1) — 래퍼 줄만 있는 로그는 모델 호출 없이 unspecified_failure 로 확정한다. 원인 줄이 있으면 절대 걸리지 않는다."""
import json
import os

import pytest

from arg import t1_rules as t1
from arg import adapter, compare as cp

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")

HEAD = "##[group]Run npm test\nnpm test\nshell: /usr/bin/bash -e {0}\n##[endgroup]\n"
WRAP = "##[error]Process completed with exit code 1.\n"


def hit(log):
    return t1.apply(log, ("unspecified",))


# ----------------------------------------------------------------------------- 규칙 동작
def test_exit_code_only_after_silent_step_is_unspecified():
    h = hit(HEAD + WRAP)
    assert h is not None and h.label == "unspecified_failure" and h.rule == "unspecified"


def test_exit_code_line_with_clear_cause_is_not_labeled():
    # 그 줄은 GitHub Actions 실패 로그 끝에 거의 항상 붙는다. 앞에 원인이 있으면 규칙은 걸리면 안 된다.
    for cause in ("FAIL src/a.test.ts\n  expected 1 to equal 2\n", "Error: EACCES: permission denied, open '/x'\n",
                  "fatal: could not read Username: terminal prompts disabled\n", "npm ERR! code ERESOLVE\n"):
        assert hit(HEAD + cause + WRAP) is None, cause


def test_npm_elifecycle_wrapper_only():
    log = HEAD + "npm ERR! code ELIFECYCLE\nnpm ERR! errno 1\n" + WRAP
    assert hit(log) is not None


def test_npm_elifecycle_with_cause_is_not_labeled():
    log = HEAD + "npm ERR! code ELIFECYCLE\nnpm ERR! errno 1\nnpm ERR! app@1.0.0 build: `tsc`\nsrc/a.ts(3,5): error TS2307: Cannot find module 'x'\n" + WRAP
    assert hit(log) is None


def test_gradle_task_failure_without_and_with_cause():
    base = "FAILURE: Build failed with an exception.\n* What went wrong:\nExecution failed for task ':app:compileJava'.\n"
    assert hit(HEAD + base) is not None
    assert hit(HEAD + base + "> Compilation failed; see the compiler error output for details.\n") is None
    assert hit(HEAD + "src/Main.java:10: error: cannot find symbol\n" + base) is None


def test_step_output_without_keywords_is_not_auto_labeled_but_weak_hint():
    # 도움말·목록·표처럼 원인 키워드는 없지만 단계가 뭔가 출력한 경우: 자동 확정하지 않고 약한 힌트만 준다.
    log = HEAD + "- requirements-xenial.apt\n- requirements-jammy.apt\n" + WRAP
    assert hit(log) is None
    s = t1.suggest(log)
    assert s["suggested_label"] == "" and s["tier"] == "weak"


def test_suggest_strict_and_none():
    assert t1.suggest(HEAD + WRAP)["tier"] == "strict" and t1.suggest_label(HEAD + WRAP) == "unspecified_failure"
    none = t1.suggest("Error: ETIMEDOUT connecting to registry\n" + WRAP)
    assert none["suggested_label"] == "" and none["tier"] == ""


def test_parse_rules():
    assert t1.parse(None) == () and t1.parse("none") == () and t1.parse("") == ()
    assert t1.parse("unspecified, unspecified") == ("unspecified",)
    with pytest.raises(ValueError):
        t1.parse("nope")


def test_rules_off_by_default_apply_nothing():
    assert t1.apply(HEAD + WRAP, ()) is None


# ----------------------------------------------------------------------------- 러너·어댑터·비교 연동
LABELS = ["unspecified_failure", "test_failure", "other"]


def _cases(tmp_path):
    cases = [
        {"id": "c1", "evidence": HEAD + WRAP, "expected_root_cause": "unspecified_failure", "category": "unspecified_failure"},
        {"id": "c2", "evidence": HEAD + "FAIL a.test.ts\n" + WRAP, "expected_root_cause": "test_failure", "category": "test_failure"},
    ]
    p = tmp_path / "cases.jsonl"
    p.write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in cases), encoding="utf-8")
    (tmp_path / "labels.json").write_text(json.dumps(LABELS), encoding="utf-8")
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "p.txt").write_text("분류: {evidence}", encoding="utf-8")
    return p


def _fake_llm(calls):
    def fake(model, prompt, temperature, max_tokens, **kw):
        calls.append(prompt)
        return {"text": "test_failure\nFAIL a.test.ts", "prompt_tokens": 50, "completion_tokens": 5, "cost_header": 0.001,
                "finish_reason": "stop", "latency_ms": 100.0, "litellm_call_id": "x"}
    return fake


def test_runner_skips_model_for_rule_cases_and_converts(tmp_path, monkeypatch):
    from arg import common as ac, runner
    cases = _cases(tmp_path)
    calls = []
    monkeypatch.setattr(ac, "call_llm", _fake_llm(calls))
    monkeypatch.setattr(ac, "price_registered", lambda m: True)
    raw = runner.run("m", "p", str(cases), repeats=2, workers=1, judge="none", prompts_dir=str(tmp_path / "prompts"),
                     log=lambda m: None, t1_rules="unspecified")
    assert len(calls) == 2                                   # c2 만 모델 호출(2회 반복), c1 은 규칙이라 호출 없음
    assert raw["config"]["t1_rules"] == ["unspecified"] and raw["config"]["t1_rule_calls"] == 2
    rule_calls = [c for c in raw["calls"] if c.get("label_source") == "rule"]
    assert len(rule_calls) == 2 and all(c["prompt_tokens"] == 0 and c["cost_header"] == 0.0 and c["latency_ms"] == 0.0 for c in rule_calls)
    doc = adapter.convert(raw, "head", "r1", trace_lookup=None)
    adapter.validate(doc)
    assert doc["run"]["evaluator"]["t1_rules"] == ["unspecified"] and doc["run"]["evaluator"]["t1_rule_calls"] == 2
    by = {(c["case_id"], c["repeat_index"]): c for c in doc["cases"]}
    c1 = by[("c1", 1)]
    assert c1["label_source"] == "rule" and c1["prediction"] == "unspecified_failure" and c1["status"] == "passed"
    assert c1["usage"]["tokens"] == {"prompt": 0, "completion": 0} and c1["usage"]["latency_ms"] == 0.0
    assert "label_source" not in by[("c2", 1)]               # 모델이 낸 라벨에는 출처 표시가 없다


def test_runner_default_does_not_apply_rules(tmp_path, monkeypatch):
    from arg import common as ac, runner
    cases = _cases(tmp_path)
    calls = []
    monkeypatch.setattr(ac, "call_llm", _fake_llm(calls))
    monkeypatch.setattr(ac, "price_registered", lambda m: True)
    raw = runner.run("m", "p", str(cases), repeats=1, workers=1, judge="none", prompts_dir=str(tmp_path / "prompts"), log=lambda m: None)
    assert len(calls) == 2                                   # 기본은 꺼짐: 두 케이스 모두 모델이 답한다(평가 오염 방지)
    assert "t1_rules" not in raw["config"]
    doc = adapter.convert(raw, "base", "r0", trace_lookup=None)
    adapter.validate(doc)
    assert "t1_rules" not in doc["run"]["evaluator"] and all("label_source" not in c for c in doc["cases"])


def test_comparability_flags_t1_rule_mismatch(tmp_path, monkeypatch):
    from arg import common as ac, runner
    cases = _cases(tmp_path)
    monkeypatch.setattr(ac, "call_llm", _fake_llm([]))
    monkeypatch.setattr(ac, "price_registered", lambda m: True)
    kw = dict(repeats=1, workers=1, judge="none", prompts_dir=str(tmp_path / "prompts"), log=lambda m: None)
    a = adapter.convert(runner.run("m", "p", str(cases), **kw), "base", "r0", trace_lookup=None)
    b = adapter.convert(runner.run("m", "p", str(cases), t1_rules="unspecified", **kw), "head", "r1", trace_lookup=None)
    c = cp.comparability(a, b)
    assert not c["comparable"] and any("T1" in r for r in c["reasons"])
    assert cp.comparability(a, a)["comparable"]
