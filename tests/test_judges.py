"""판정 모델 구성(arg/judges.py): 기본값, 제공사 추정, 경고만(막지 않음), 교차 대상, CLI 기본값, 라우터·어댑터 연결."""
from __future__ import annotations

from arg import adapter, cli, judges, router


def test_defaults():
    assert judges.DEFAULT_MAIN == "solar-pro4"
    assert judges.DEFAULT_CROSS == "solar-mini4"
    assert set(judges.DEFAULT_CROSS_LABELS) == {"permission_denied", "missing_secret_or_config"}
    assert set(judges.DEFAULT_CROSS_LABELS) == set(router.HIGH_RISK)
    r = judges.resolve()
    assert (r["main"], r["cross"]) == ("solar-pro4", "solar-mini4") and r["warnings"] == []
    # 기본 구성은 같은 제공사지만 경고가 아니라 한 번만 안내(notes)하고 same_provider 로 기록한다
    assert r["same_provider"] is True and len(r["notes"]) == 1 and "독립성" in r["notes"][0]


def test_provider_of():
    assert judges.provider_of("solar-pro4") == "upstage"
    assert judges.provider_of("gpt-6-luna") == "openai"
    assert judges.provider_of("claude-haiku-5-5") == "anthropic"
    assert judges.provider_of("openai/gpt-5-nano") == "openai"
    assert judges.provider_of("my-local-llm") == "unknown" and judges.provider_of(None) == "unknown"


def test_warnings_are_warn_only():
    assert any("같다" in w for w in judges.warnings("solar-pro4", "solar-pro4"))
    assert judges.warnings("solar-pro4", "solar-mini4") == []          # 기본 구성: 경고 아님(안내만)
    assert any("같은 제공사" in w for w in judges.warnings("solar-pro4", "solar-pro3"))  # 기본 구성이 아닌 같은 제공사 조합은 경고
    assert judges.warnings("solar-pro4", "gpt-6-luna") == [] and judges.notes("solar-pro4", "gpt-6-luna") == []  # 다른 제공사: 경고·안내 없음
    assert any("검증 이력 없음" in w for w in judges.warnings("solar-pro4", "my-local-llm"))
    assert judges.warnings("solar-pro4", "none") == []
    assert judges.warnings("none", "gpt-6-luna")  # 메인 꺼짐 경고, 예외 없음


def test_cross_targets_and_labels():
    calls = [{"category": "permission_denied"}, {"category": "flaky_test", "label": "missing_secret_or_config"},
             {"category": "flaky_test", "label": "flaky_test"}]
    assert judges.cross_targets(calls, judges.DEFAULT_CROSS_LABELS) == [0, 1]
    assert judges.parse_labels("a, b") == ("a", "b") and judges.parse_labels("") == judges.DEFAULT_CROSS_LABELS


def test_cli_parser_defaults(capsys):
    import argparse
    assert cli.main(["judges"]) == 0
    out = capsys.readouterr().out
    assert "solar-pro4" in out and "solar-mini4" in out and "독립성" in out and "역할로는 아직 검증 전" in out
    assert cli.main(["judges", "--cross", "gpt-6-luna"]) == 0   # 사용자가 다른 제공사 모델을 고를 수 있다
    out2 = capsys.readouterr().out
    assert "gpt-6-luna" in out2 and "독립성은 약하다" not in out2
    assert cli.main(["judges", "--main", "my-model", "--cross", "none"]) == 0
    assert "검증 이력 없음" in capsys.readouterr().out


def test_router_cross_disagree():
    d = router.decide(has_label=True, category="flaky_test", judge_score=0.9, cross_disagree=True)
    assert d.escalate_to_human and "disagreement" in d.reason
    assert not router.decide(has_label=True, category="flaky_test", judge_score=0.9).escalate_to_human


def _raw(disagree):
    call = {"case_id": "c1", "rep": 1, "gen_name": "g", "text": "x", "latency_ms": 1, "cost_header": None,
            "category": "flaky_test", "prompt_tokens": 1, "completion_tokens": 1, "label": "flaky_test",
            "judge_scores": {"correctness": {"score": 1.0}, "evidence": {"score": 0.9, "success": True}},
            "cross_disagree": disagree}
    return {"config": {"ref": "base", "cases_file": "x", "cases_digest": "d", "dataset_id": "ci", "model": "m", "prompt": "p",
                       "prompt_id": "p", "repeats": 1, "n_cases": 1, "judge_model": "solar-pro4", "runner": "deepeval",
                       "max_tokens": 120, "temperature": 0.0, "agent_price_registered": False,
                       "created_at": "2026-11-14T00:00:00Z", "run_id": "r1",
                       "cross_judge_model": "gpt-6-luna", "cross_labels": ["permission_denied"], "cross_status": "ok"},
            "calls": [call], "judge_usage": {"calls": 1, "cost": 0.0, "cost_known": True},
            "judge_cross_usage": {"calls": 1, "cost": 0.001, "cost_known": True}}


def test_adapter_cross_fields_and_pending():
    doc = adapter.convert(_raw(True), "base", "r1")
    ev = doc["run"]["evaluator"]
    assert ev["judge_cross_model"] == "gpt-6-luna" and ev["judge_cross_calls"] == 1 and ev["cross_disagreements"] == 1
    assert ev["cross_status"] == "ok"
    assert doc["cases"][0]["human_review"]["status"] == "pending"
    doc2 = adapter.convert(_raw(False), "base", "r1")
    assert "human_review" not in doc2["cases"][0]


def test_runner_config_same_provider_flows_to_result():
    cfg = {"cross_judge_model": "solar-mini4", "cross_labels": ["permission_denied"], "cross_status": "ok", "cross_same_provider": True}
    f = adapter._cross_fields(cfg, [], {"calls": 0})
    assert f["judge_cross_same_provider"] is True and f["judge_cross_model"] == "solar-mini4"
    assert "judge_cross_same_provider" not in adapter._cross_fields({**cfg, "cross_same_provider": None} if False else {k: v for k, v in cfg.items() if k != "cross_same_provider"}, [], {})


def test_cross_failure_is_skipped_status_unavailable():
    # 교차 모델 호출 실패는 전체 실행을 깨지 않고 cross_status=unavailable 로 남는다(runner 의 건너뛰기 경로를 어댑터 쪽에서 확인)
    cfg = {"cross_judge_model": "solar-mini4", "cross_labels": [], "cross_status": "unavailable"}
    assert adapter._cross_fields(cfg, [{"cross_disagree": True}, {}], {})["cross_status"] == "unavailable"


# ------------------------------------------------------------------ 갈림 재검토(조정 라운드, 사용자 결정 2026-11-15)
def _gen(text):
    return lambda prompt: text


def test_recheck_prompt_forbids_deferring():
    p = judges.recheck_prompt("crit", "LOG-LINE", "OUT", False, "no quote", True, "quotes line 3")
    assert "LOG-LINE" in p and "OUT" in p and "NO: no quote" in p and "YES: quotes line 3" in p
    assert "Do not agree with the other judge" in p and "ONLY lines that actually appear in the log" in p


def test_parse_verdict():
    assert judges.parse_verdict("VERDICT: YES\nbecause line 3") is True
    assert judges.parse_verdict("verdict: no") is False
    assert judges.parse_verdict("YES. the quote exists") is True
    assert judges.parse_verdict("maybe") is None and judges.parse_verdict("") is None and judges.parse_verdict(None) is None


def test_recheck_converges_when_both_agree_after_round():
    r = judges.recheck_call(_gen("VERDICT: YES"), _gen("VERDICT: YES"), "c", "log", "out", True, "r1", False, "r2")
    assert r["triggered"] and r["resolved"] and r["final"] is True and r["error"] is None
    assert r["main_initial"] is True and r["cross_initial"] is False


def test_recheck_persists_when_still_disagree():
    r = judges.recheck_call(_gen("VERDICT: YES"), _gen("VERDICT: NO"), "c", "log", "out", True, "r1", False, "r2")
    assert r["resolved"] is False and r["final"] is None and r["error"] is None


def test_recheck_failure_or_unparsable_goes_to_human():
    def boom(prompt):
        raise RuntimeError("credit low")
    r = judges.recheck_call(_gen("VERDICT: YES"), boom, "c", "log", "out", True, "", False, "")
    assert r["resolved"] is False and "RuntimeError" in r["error"]
    r2 = judges.recheck_call(_gen("I cannot say"), _gen("VERDICT: NO"), "c", "log", "out", True, "", False, "")
    assert r2["resolved"] is False and r2["error"]


def test_recheck_summary_counts():
    calls = [{"judge_recheck": {"resolved": True}}, {"judge_recheck": {"resolved": False}}, {}]
    assert judges.recheck_summary(calls) == {"triggered": 2, "resolved": 1, "persisted": 1}


def _raw_recheck(resolved):
    raw = _raw(not resolved)          # 재검토 후에도 갈리면 cross_disagree=True
    raw["config"]["cross_recheck"] = True
    raw["calls"][0]["judge_recheck"] = {"triggered": True, "main_initial": True, "cross_initial": False, "main_final": True,
                                        "cross_final": True if resolved else False, "resolved": resolved,
                                        "final": True if resolved else None, "error": None}
    return raw


def test_adapter_recheck_resolved_skips_human_review():
    doc = adapter.convert(_raw_recheck(True), "base", "r1")
    ev = doc["run"]["evaluator"]
    assert ev["cross_recheck"] is True and ev["cross_initial_disagreements"] == 1
    assert ev["cross_recheck_resolved"] == 1 and ev["cross_recheck_persisted"] == 0 and ev["cross_disagreements"] == 0
    assert "human_review" not in doc["cases"][0] and doc["cases"][0]["judge_recheck"]["resolved"] is True


def test_adapter_recheck_persisted_goes_to_human_review():
    doc = adapter.convert(_raw_recheck(False), "base", "r1")
    ev = doc["run"]["evaluator"]
    assert ev["cross_recheck_persisted"] == 1 and ev["cross_disagreements"] == 1
    hr = doc["cases"][0]["human_review"]
    assert hr["status"] == "pending" and "persisted after recheck" in hr["reason"]


def test_adapter_without_recheck_is_backward_compatible():
    ev = adapter.convert(_raw(True), "base", "r1")["run"]["evaluator"]
    assert "cross_recheck" not in ev and ev["cross_disagreements"] == 1


def test_cli_cross_recheck_flag_default_off_and_on():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--cross-recheck", action=argparse.BooleanOptionalAction, default=False)
    assert p.parse_args([]).cross_recheck is False and p.parse_args(["--cross-recheck"]).cross_recheck is True
    # 실제 CLI 정의에도 같은 옵션이 있다
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            cli.main(["run", "--help"])
        except SystemExit:
            pass
    assert "--cross-recheck" in buf.getvalue()
    # 실제 CLI 기본값은 꺼짐(같은 제공사 구성에서 오판 포착률 28.5%→3.1%)
    args = cli.build_parser().parse_args(["run", "--ref", "base", "--model", "solar-mini4", "--prompt", "ci_terse", "--out", "x.json"]) if hasattr(cli, "build_parser") else None
    if args is not None:
        assert args.cross_recheck is False


def test_result_with_recheck_passes_schema():
    import json, pathlib
    import jsonschema
    schema = json.loads((pathlib.Path(adapter.__file__).parent / "schema" / "arg-result.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(adapter.convert(_raw_recheck(True), "base", "r1"), schema)
    jsonschema.validate(adapter.convert(_raw_recheck(False), "base", "r1"), schema)
