"""모델·프롬프트 버전 기록(arg/versions.py): 호출 응답에서 기록, 결과 JSON, 비교 가능성·권고, 리포트, 예전 결과 호환.
실제 모델 호출 없음(가짜 게이트웨이 응답). 실제 응답 필드는 2026-11-16 LiteLLM 1.104.0 + Upstage solar-mini4 호출 2회로 확인한 모양을 따랐다."""
from __future__ import annotations

import copy
import json
import pathlib

import jsonschema

from arg import adapter, common, compare as cp, versions as ver

FX = pathlib.Path(__file__).parent / "fixtures"
SCHEMA = json.loads((pathlib.Path(adapter.__file__).parent / "schema" / "arg-result.schema.json").read_text(encoding="utf-8"))


class _Resp:
    def __init__(self, body, headers=None):
        self._b, self.headers = json.dumps(body).encode(), headers or {}

    def read(self, *a):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _body(model="solar-mini4"):
    return {"model": model, "choices": [{"message": {"content": "oom_killed"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2}}


# ---------------------------------------------------------------- 호출 응답에서 기록
def test_call_llm_records_gateway_headers(monkeypatch):
    hdrs = {"x-litellm-model-name": "openai/solar-mini4", "x-litellm-model-id": "d84d" + "0" * 60, "x-litellm-version": "1.104.0",
            "x-litellm-model-api-base": "https://api.upstage.ai/v1"}
    monkeypatch.setattr(common, "_req", lambda path, body, method: _Resp(_body(), hdrs))
    monkeypatch.setattr(common, "_LEARNED", {})
    r = common.call_llm("solar-mini4", "hi")
    assert r["response_model"] == "solar-mini4"
    assert r["gateway_model_name"] == "openai/solar-mini4" and r["gateway_version"] == "1.104.0" and len(r["gateway_model_id"]) == 64
    assert "api.upstage.ai" not in json.dumps(r)            # api_base 는 내부 주소일 수 있어 기록하지 않는다


def test_call_llm_leaves_unknown_fields_null_instead_of_guessing(monkeypatch):
    monkeypatch.setattr(common, "_req", lambda path, body, method: _Resp({k: v for k, v in _body().items() if k != "model"}, {}))
    monkeypatch.setattr(common, "_LEARNED", {})
    r = common.call_llm("solar-mini4", "hi")
    assert r["response_model"] is None and r["gateway_model_name"] is None and r["gateway_model_id"] is None and r["gateway_version"] is None


# ---------------------------------------------------------------- 결과 JSON
def _calls(models, gw_names=None):
    out = []
    for i, m in enumerate(models):
        out.append({"case_id": f"c{i}", "rep": 1, "gen_name": f"g{i}", "text": "oom_killed", "latency_ms": 100, "cost_header": None,
                    "category": "infra", "prompt_tokens": 10, "completion_tokens": 5, "label": "oom_killed", "response_model": m,
                    "gateway_model_name": (gw_names or [None] * len(models))[i], "gateway_version": "1.104.0" if gw_names else None,
                    "sent_params": {"temperature": 0.0, "max_tokens": 120}, "applied_tweaks": [],
                    "judge_scores": {"correctness": {"score": 1.0}}})
    return out


def _raw(models, gw_names=None, judge_usage=None, cross=None, prompt="ci_terse", prompt_ref=None, prompt_source=None):
    calls = _calls(models, gw_names)
    cfg = {"ref": "base", "cases_file": "x", "cases_digest": "d", "dataset_id": "ci", "model": "solar-mini4", "prompt": prompt,
           "prompt_digest": "abc123", "repeats": 1, "n_cases": len(calls), "judge_model": "solar-pro4", "runner": "deepeval",
           "max_tokens": 120, "temperature": 0.0, "agent_price_registered": False, "created_at": "2026-11-16T00:00:00Z", "run_id": "r1"}
    if prompt_ref:
        cfg["prompt_ref"] = prompt_ref
    if prompt_source:
        cfg["prompt_source"] = prompt_source
    if cross:
        cfg.update({"cross_judge_model": "gpt-6-luna", "cross_labels": ["permission_denied"], "cross_status": "ok"})
    raw = {"config": cfg, "calls": calls,
           "judge_usage": judge_usage or {"calls": 2, "cost": 0.0, "cost_known": True, "response_models": ["solar-pro4"],
                                          "sent_params": [{"temperature": 0.0, "max_tokens": 900}], "applied_tweaks": []}}
    if cross:
        raw["judge_cross_usage"] = cross
    return raw


def test_result_records_counts_gateway_names_and_status():
    doc = adapter.convert(_raw(["solar-mini4"] * 3, ["openai/solar-mini4"] * 3), "base", "r1")
    ag = doc["run"]["agent"]
    assert ag["response_models"] == ["solar-mini4"] and ag["response_model_counts"] == {"solar-mini4": 3} and ag["response_model_missing_calls"] == 0
    assert ag["gateway_model_names"] == ["openai/solar-mini4"] and ag["gateway_versions"] == ["1.104.0"]
    assert ag["version_status"] == "alias_only"          # 응답 식별자가 요청한 이름과 같다 = 제공사가 실제 버전을 알려 주지 않음
    jsonschema.validate(doc, SCHEMA)


def test_status_snapshot_when_provider_returns_a_different_identifier():
    doc = adapter.convert(_raw(["solar-mini4-2611", "solar-mini4-2611"]), "base", "r1")
    assert doc["run"]["agent"]["version_status"] == "snapshot"
    jsonschema.validate(doc, SCHEMA)


def test_mixed_identifiers_in_one_run_are_recorded_with_counts():
    doc = adapter.convert(_raw(["snap-a", "snap-a", "snap-b"]), "base", "r1")
    ag = doc["run"]["agent"]
    assert ag["response_models"] == ["snap-a", "snap-b"] and ag["response_model_counts"] == {"snap-a": 2, "snap-b": 1}
    assert ver.summarize(doc)["agent"]["mixed"] is True


def test_calls_without_a_model_field_are_counted_and_status_is_unknown():
    doc = adapter.convert(_raw([None, None]), "base", "r1")
    ag = doc["run"]["agent"]
    assert ag["response_models"] == [] and ag["response_model_missing_calls"] == 2 and ag["version_status"] == "unknown"
    assert "gateway_model_names" not in ag               # 모르는 값은 만들지 않는다
    jsonschema.validate(doc, SCHEMA)


def test_judge_and_cross_judge_versions_are_recorded_separately():
    ju = {"calls": 4, "cost": 0.0, "cost_known": True, "response_models": ["solar-pro4"], "sent_params": [{}], "applied_tweaks": [],
          "response_model_counts": {"solar-pro4": 4}, "gateway_model_names": ["openai/solar-pro4"], "gateway_model_ids": ["h1"], "gateway_versions": ["1.104.0"]}
    cu = {"calls": 2, "cost": 0.0, "cost_known": True, "prompt_tokens": 1, "completion_tokens": 1, "response_models": ["gpt-6-luna-2611"],
          "response_model_counts": {"gpt-6-luna-2611": 2}, "gateway_model_names": ["openai/gpt-6-luna"]}
    doc = adapter.convert(_raw(["solar-mini4"], judge_usage=ju, cross=cu), "base", "r1")
    ev = doc["run"]["evaluator"]
    assert ev["judge_response_model_counts"] == {"solar-pro4": 4} and ev["judge_gateway_model_names"] == ["openai/solar-pro4"]
    assert ev["judge_version_status"] == "alias_only"
    assert ev["judge_cross_response_models"] == ["gpt-6-luna-2611"] and ev["judge_cross_version_status"] == "snapshot"
    assert ev["judge_cross_gateway_model_names"] == ["openai/gpt-6-luna"]
    jsonschema.validate(doc, SCHEMA)


def test_old_raw_without_any_version_data_adds_no_fields():
    raw = _raw(["solar-mini4"])
    for c in raw["calls"]:
        for k in ("response_model", "gateway_model_name", "gateway_version"):
            c.pop(k, None)
    doc = adapter.convert(raw, "base", "r1")
    assert doc["run"]["agent"]["response_models"] == []      # 예전 동작 그대로
    assert "version_status" in doc["run"]["agent"]           # 새 raw 는 '식별자 없음(unknown)'으로 남긴다
    old = json.loads((FX / "base.json").read_text(encoding="utf-8"))
    s = ver.summarize(old)
    assert s["agent"]["status"] == "no_record" and s["judge"]["status"] == "no_record"
    assert s["prompt"]["version"] is None and s["prompt"]["source"] is None


# ---------------------------------------------------------------- 프롬프트 버전
def test_split_ref():
    assert ver.split_ref("ci@v3") == ("ci", 3)
    assert ver.split_ref("ci") == ("ci", None)
    assert ver.split_ref("ci@v0") == ("ci@v0", None) and ver.split_ref("ci@vx") == ("ci@vx", None)
    assert ver.split_ref("a@b@v12") == ("a@b", 12)


def test_prompt_identity_for_file_registry_and_builtin():
    f = adapter.convert(_raw(["m"], prompt="ci_terse"), "base", "r1")["run"]["agent"]
    assert (f["prompt_id"], f["prompt_name"], f["prompt_version"], f["prompt_source"]) == ("ci_terse", "ci_terse", None, "file")
    v = adapter.convert(_raw(["m"], prompt="ci_v3", prompt_ref="ci@v3", prompt_source="registry"), "base", "r1")["run"]["agent"]
    assert (v["prompt_id"], v["prompt_name"], v["prompt_version"], v["prompt_source"]) == ("ci@v3", "ci", 3, "registry")
    named = adapter.convert(_raw(["m"], prompt="ci@v2"), "base", "r1")["run"]["agent"]
    assert (named["prompt_name"], named["prompt_version"], named["prompt_source"]) == ("ci", 2, "file")
    jsonschema.validate(adapter.convert(_raw(["m"], prompt_ref="ci@v3", prompt_source="registry"), "base", "r1"), SCHEMA)


# ---------------------------------------------------------------- 비교
def _fx(**kw):
    d = json.loads((FX / "base.json").read_text(encoding="utf-8"))
    for path, val in kw.items():
        sect, key = path.split("__", 1)
        d["run"][sect][key] = val
    return d


def _recorded(agent=("solar-mini4", "openai/solar-mini4"), judge=("solar-pro4", "openai/solar-pro4"), gwv="1.104.0", **extra):
    d = _fx()
    d["run"]["agent"].update({"response_models": [agent[0]], "response_model_counts": {agent[0]: 72}, "gateway_model_names": [agent[1]],
                              "gateway_versions": [gwv], "version_status": "alias_only" if agent[0] == "solar-mini4" else "snapshot"})
    d["run"]["evaluator"].update({"judge_response_models": [judge[0]], "judge_response_model_counts": {judge[0]: 10},
                                  "judge_gateway_model_names": [judge[1]], "judge_gateway_versions": [gwv], "judge_version_status": "alias_only"})
    for k, v in extra.items():
        sect, key = k.split("__", 1)
        d["run"][sect][key] = v
    return d


def test_judge_gateway_upstream_model_change_makes_runs_incomparable():
    out = cp.compare(_recorded(), _recorded(judge=("solar-pro4", "openai/solar-pro4-2611")))
    comp = out["comparison"]["comparability"]
    assert comp["comparable"] is False and any("게이트웨이 상위 모델 이름" in r for r in comp["reasons"])


def test_agent_actual_identifier_change_is_shown_but_does_not_block():
    out = cp.compare(_recorded(), _recorded(agent=("solar-mini4-2611", "openai/solar-mini4-2611")))
    assert out["comparison"]["comparability"]["comparable"] is True
    adv = out["comparison"]["advisory"]
    assert any("에이전트 모델 `solar-mini4` 는 요청한 이름이 같지만 실제 식별자가 다르다" in a and "변경 내용" in a for a in adv)


def test_record_on_one_side_only_is_noted_and_not_blocked():
    out = cp.compare(_fx(), _recorded())
    assert out["comparison"]["comparability"]["comparable"] is True
    adv = out["comparison"]["advisory"]
    assert any("에이전트 모델 버전 기록이 base 쪽에는 없다" in a for a in adv)


def test_no_record_on_both_sides_is_silent_in_advisory_and_shown_in_table():
    b, h = _fx(), _fx()
    out = cp.compare(b, h)
    assert not any("버전 기록" in a for a in out["comparison"]["advisory"])
    md = cp.markdown(b, h, out["comparison"])
    assert "모델·프롬프트 버전 기록" in md and "기록 없음" in md


def test_mixed_identifiers_and_gateway_version_change_are_advised():
    h = _recorded(gwv="1.105.0")
    h["run"]["agent"].update({"response_models": ["a", "b"], "response_model_counts": {"a": 60, "b": 12}})
    adv = cp.compare(_recorded(), h)["comparison"]["advisory"]
    assert any("한 실행 안에 서로 다른 식별자" in a and "head 에이전트" in a for a in adv)
    assert any("게이트웨이(LiteLLM) 버전이 다르다(1.104.0 → 1.105.0)" in a for a in adv)


def test_markdown_table_lists_requested_response_and_gateway_names():
    b, h = _recorded(), _recorded()
    md = cp.markdown(b, h, cp.compare(b, h)["comparison"])
    assert "`solar-mini4` · 응답 `solar-mini4`×72 · 게이트웨이 `openai/solar-mini4` (별칭만 확인(제공사가 실제 버전을 알려 주지 않음))" in md


def test_prompt_same_version_but_different_digest_is_flagged():
    b, h = _fx(), _fx()
    for d, dg in ((b, "aaaa"), (h, "bbbb")):
        d["run"]["agent"].update({"prompt_id": "ci@v3", "prompt_name": "ci", "prompt_version": 3, "prompt_source": "registry", "prompt_digest": dg})
    adv = cp.compare(b, h)["comparison"]["advisory"]
    assert any("이름과 버전(v3)이 같은데 내용 지문이 다르다" in a for a in adv)


def test_prompt_version_missing_on_one_side_is_flagged_only_for_new_results():
    b, h = _fx(), _fx()
    b["run"]["agent"].update({"prompt_id": "ci@v1", "prompt_name": "ci", "prompt_version": 1, "prompt_source": "registry", "prompt_digest": "aaaa"})
    h["run"]["agent"].update({"prompt_id": "ci", "prompt_name": "ci", "prompt_version": None, "prompt_source": "file", "prompt_digest": "bbbb"})
    adv = cp.compare(b, h)["comparison"]["advisory"]
    assert any("프롬프트 버전이 head 쪽에만 없다" in a for a in adv)
    # 예전 결과(prompt_source 기록 없음) 두 개를 견줄 때는 새 안내가 나오지 않는다
    assert not any("버전이 " in a and "쪽에만 없다" in a for a in cp.compare(_fx(), _fx())["comparison"]["advisory"])


def test_comparison_carries_versions_for_the_console():
    b, h = _recorded(), _recorded()
    cmp_ = cp.compare(b, h)
    assert cmp_["base"]["versions"]["agent"]["status"] == "alias_only"
    assert cmp_["comparison"]["versions"]["head"]["judge"]["requested"] == "solar-pro4"


def test_arg_report_path_shows_the_version_table_from_a_saved_comparison_json():
    """`arg report` 는 저장된 비교 JSON 에서 마크다운을 다시 만든다. 버전 기록이 없던 예전 비교 JSON 도 그대로 읽혀야 한다."""
    from arg import cli
    b, h = _recorded(), _recorded(judge=("solar-pro4", "openai/solar-pro4"))
    res = cp.compare(b, h)
    md = cli._md_from_cmp(res, links=False)
    assert "모델·프롬프트 버전 기록" in md and "| 에이전트 모델 |" in md and "| 판정 모델 |" in md
    old = copy.deepcopy(res)
    for side in ("base", "head"):
        old[side].pop("versions", None)
        for k in list(old[side]["agent"]):
            if k.startswith(("response", "gateway", "version", "prompt_name", "prompt_version", "prompt_source")):
                old[side]["agent"].pop(k)
    old["comparison"].pop("versions", None)
    assert "기록 없음" in cli._md_from_cmp(old, links=False)
