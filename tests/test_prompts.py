"""공개 프롬프트 템플릿(arg/prompts, docs/prompts.md): 기본 렌더 = 검증된 프롬프트(바이트 동일), 구획 덮어쓰기, 잠금·자리·변수·라벨 검사,
경고 1회, 결과 기록, 판정 프롬프트 지문이 다르면 비교 불가, CLI. 모델 호출 없음."""
import copy
import json
import pathlib

import pytest

from arg import cli, compare as cp, judges, prompts as P, runner

FX = pathlib.Path(__file__).parent / "fixtures"
L = lambda n: json.loads((FX / n).read_text(encoding="utf-8"))

# 검증된 분류 프롬프트(P1 = 벤치마크 p1_xml_v4)의 지문과 판정 기준의 지문. 템플릿을 고치면 이 값이 달라진다 = 검증 결과가 더는 유효하지 않다는 뜻이다.
P1_DIGEST = "931174f922c65894"
CRITERIA_DIGEST = "5e807e46ac32a0ee"
RECHECK_DIGEST = "29dda460a0df1c3b"

# 예전 하드코딩 문자열(arg/runner.py EVIDENCE_CRITERIA, arg/judges.py recheck_prompt)을 그대로 얼려 둔 사본: 템플릿 렌더 결과가 바이트 단위로 같아야 한다.
OLD_CRITERIA = (
    "The actual output states a root cause and then gives Evidence. Judge whether the Evidence quotes or cites specific lines "
    "that actually appear in the input log and that genuinely support the stated root cause. Penalize evidence that is vague, "
    "fabricated, not present in the log, or unrelated to the stated cause."
)


def old_recheck(criteria, log, output, own_ok, own_reason, other_ok, other_reason):
    vw = lambda ok: "YES" if ok else "NO"
    own_r = (own_reason or "(no reason recorded)")[:400]
    oth_r = (other_reason or "(no reason recorded)")[:400]
    return (
        "You are re-checking one judgment. Two judges rated the same agent output and DISAGREED.\n"
        f"Criterion: {criteria}\n\n"
        f"=== LOG (the only ground truth) ===\n{log}\n\n"
        f"=== AGENT OUTPUT ===\n{output}\n\n"
        f"=== YOUR EARLIER VERDICT ===\n{vw(own_ok)}: {own_r}\n\n"
        f"=== THE OTHER JUDGE'S VERDICT ===\n{vw(other_ok)}: {oth_r}\n\n"
        "Decide again using ONLY lines that actually appear in the log. Do not agree with the other judge, or keep your earlier "
        "verdict, just to reach agreement: change your verdict only if the log lines justify it. "
        "On the first line answer exactly 'VERDICT: YES' (the Evidence quotes or cites log lines that really support the stated "
        "root cause) or 'VERDICT: NO'. Then give one short sentence of reason."
    )


def ov(text):
    return P.parse_override(text)


# ---------------------------------------------------------------- 기본 렌더 = 검증된 프롬프트
def test_default_digests_are_the_validated_ones():
    assert P.recommended_digest("classify-p1") == P1_DIGEST
    assert P.recommended_digest("judge-evidence") == CRITERIA_DIGEST
    assert P.recommended_digest("judge-recheck") == RECHECK_DIGEST
    assert P.resolve("classify-p1").recommended and P.resolve("classify-p1").changed == []


def test_digest_function_matches_runner_digest():
    for t in ("abc", "줄\r\n바꿈", P.resolve("classify-p1").text):
        assert P.prompt_digest(t) == runner.prompt_digest(t)


def test_judge_criteria_renders_byte_identical_to_old_constant():
    assert P.resolve("judge-evidence").text == OLD_CRITERIA == runner.EVIDENCE_CRITERIA
    assert P.prompt_digest(OLD_CRITERIA) == CRITERIA_DIGEST


@pytest.mark.parametrize("args", [
    ("CRIT", "LOG", "OUT", True, "reason a", False, "reason b"),
    ("c", "로그 {{criteria}} {{log}} {x}", "출력 {{own_reason}}", False, None, True, ""),
    ("c" * 50, "l\nm\n", "o", True, "x" * 900, False, "y" * 900),     # 400자 상한
])
def test_recheck_prompt_renders_byte_identical_to_old_function(args):
    assert judges.recheck_prompt(*args) == old_recheck(*args)


def test_values_containing_template_syntax_are_not_reinterpreted():
    out = judges.recheck_prompt("C", "{{criteria}} and {{log}}", "{{output}}", True, "{{own_reason}}", False, "r")
    assert "{{criteria}} and {{log}}" in out and "{{output}}" in out and "{{own_reason}}" in out
    assert out == old_recheck("C", "{{criteria}} and {{log}}", "{{output}}", True, "{{own_reason}}", False, "r")


def test_classify_template_has_the_14_labels_and_locked_output_and_log():
    from arg.datasets.labels import LABELS
    t = P.load("classify-p1")
    assert t.get("output").locked and t.get("log").locked and not t.get("categories").locked
    import re
    assert sorted(re.findall(r"^- ([a-z_]+):", t.get("categories").body, flags=re.M)) == sorted(LABELS)
    assert t.text().count("{LOG}") == 1 and "{LOG}" in t.get("log").body


# ---------------------------------------------------------------- 덮어쓰기
def test_section_override_changes_only_that_section():
    base = P.load("classify-p1")
    r = P.resolve("classify-p1", ov("#@@ section boundaries\n## boundaries\n- 내 규칙 하나\n\n"))
    assert r.changed == ["boundaries"] and not r.recommended and r.problems == []
    assert r.digest != P1_DIGEST
    other = [n for n in base.names() if n != "boundaries"]
    assert all(r.section_digests[n] == P.section_digest(base.get(n)) for n in other)
    assert "- 내 규칙 하나" in r.text


def test_override_with_same_content_is_still_recommended():
    base = P.load("classify-p1")
    text = "#@@ section goal\n" + base.get("goal").body
    r = P.resolve("classify-p1", ov(text))
    assert r.changed == [] and r.recommended and r.digest == P1_DIGEST


def test_full_template_file_can_be_used_as_override():
    full = (P.TEMPLATE_DIR / "classify_p1.txt").read_text(encoding="utf-8")
    r = P.resolve("classify-p1", ov(full))
    assert r.recommended and r.problems == []


@pytest.mark.parametrize("sec", ["output", "log"])
def test_locked_sections_cannot_be_changed(sec):
    r = P.resolve("classify-p1", ov(f"#@@ section {sec}\n바뀐 내용\n"))
    assert any("잠금" in p and sec in p for p in r.problems)


def test_recheck_locked_sections_cannot_be_changed_but_guidance_can():
    bad = P.resolve("judge-recheck", ov("#@@ section answer_format locked nonl\nAnswer however you like.\n"))
    assert any("answer_format" in p for p in bad.problems)
    ok = P.resolve("judge-recheck", ov("#@@ section guidance sp\n로그에 있는 줄만 근거로 다시 판단하라.\n"))
    assert ok.problems == [] and ok.changed == ["guidance"]
    assert "VERDICT: YES" in P.recheck_text(ok, "c", "l", "o", True, "a", False, "b")


def test_log_slot_must_appear_once_in_locked_section_only():
    r = P.resolve("classify-p1", ov("#@@ section examples\n<examples>\n{LOG}\n</examples>\n\n"))
    assert any("로그 자리" in p for p in r.problems)
    r2 = P.resolve("classify-p1", ov("#@@ section goal\n<goal>{evidence}</goal>\n\n"))
    assert any("evidence" in p for p in r2.problems)


def test_label_list_cannot_be_changed():
    cat = P.load("classify-p1").get("categories").body
    r = P.resolve("classify-p1", ov("#@@ section categories\n" + cat.replace("- oom_killed:", "- memory_problem:")))
    assert any("라벨 목록" in p for p in r.problems)
    ex = P.load("classify-p1").get("examples").body.replace('"label": "other"', '"label": "weird"')
    r2 = P.resolve("classify-p1", ov("#@@ section examples\n" + ex))
    assert any("모르는 라벨" in p for p in r2.problems)


def test_unknown_section_name_is_reported():
    r = P.resolve("classify-p1", ov("#@@ section nonexistent\nx\n"))
    assert r.foreign == ["nonexistent"]
    with pytest.raises(P.PromptError):
        P.split_group(ov("#@@ section nonexistent\nx\n"))


def test_user_variables():
    o = ov("#@@ section goal\n<goal>Team {{team}} root cause.</goal>\n\n")
    r = P.resolve("classify-p1", o)
    assert r.notes and "team" in r.notes[0]
    with pytest.raises(P.PromptError):
        P.render(r)                                   # 채워지지 않은 변수는 렌더를 거부
    r2 = P.resolve("classify-p1", o, {"team": "platform"})
    assert "Team platform root cause." in P.render(r2) and not r2.notes
    r3 = P.resolve("classify-p1", o, {"team": "x"} | {})
    assert P.parse_vars(["a=1", "b=x=y"]) == {"a": "1", "b": "x=y"}
    with pytest.raises(P.PromptError):
        P.parse_vars(["novalue"])


def test_system_slots_are_forbidden_in_editable_sections_and_as_variable_names():
    r = P.resolve("judge-recheck", ov("#@@ section guidance sp\n로그 {{log}} 를 보라.\n"))
    assert any("시스템 자리" in p for p in r.problems)
    r2 = P.resolve("judge-recheck", None, {"log": "x"})
    assert any("시스템 자리와 같다" in p for p in r2.problems)


def test_fill_log_supports_both_slots_and_does_not_rescan():
    assert P.fill_log("a {evidence} b {evidence}", "L {evidence}") == "a L {evidence} b L {evidence}"   # 예전 의미(모두 치환)
    assert P.fill_log("a {LOG} b", "{LOG}{{x}}") == "a {LOG}{{x}} b"


def test_resolve_agent_file_vs_template(tmp_path):
    (tmp_path / "mine.txt").write_text("hello {evidence}", encoding="utf-8")
    text, res = P.resolve_agent("mine", str(tmp_path), None, None)
    assert text == "hello {evidence}" and res is None
    with pytest.raises(P.PromptError):
        P.resolve_agent("mine", str(tmp_path), ov("#@@ section goal\nx\n"), None)    # 직접 만든 파일에는 덮어쓰기를 쓰지 않는다
    text, res = P.resolve_agent("classify-p1", str(tmp_path), None, None)
    assert res.recommended and runner.prompt_digest(text) == P1_DIGEST
    with pytest.raises(FileNotFoundError):
        P.resolve_agent("nope", str(tmp_path), None, None)


def test_judge_set_digest_and_split_across_templates():
    s = P.resolve_judge()
    assert s.recommended and s.changed == [] and s.digest == P.default_group_digest()
    s2 = P.resolve_judge(ov("#@@ section criteria\nMy criteria.\n#@@ section guidance sp\n다시 판단하라.\n"))
    assert s2.changed == ["criteria", "guidance"] and not s2.recommended and s2.digest != s.digest and s2.evidence.text == "My criteria."


def test_notice_text():
    assert P.notice_text(None, []) is None
    n = P.notice_text(["boundaries"], ["criteria"])
    assert n.startswith("[프롬프트 안내] 권장 프롬프트가 아닙니다") and "boundaries" in n and "criteria" in n
    assert "정확도·형식 성공률이 보장되지 않고 이전 결과와 비교할 수 없습니다" in n


# ---------------------------------------------------------------- 결과 기록·비교
def test_adapter_fields_and_schema_accept_them():
    from arg import adapter
    info = P.info(P.resolve("classify-p1", ov("#@@ section boundaries\n## boundaries\n- x\n\n")))
    f = adapter._prompt_fields(info)
    assert f["prompt_template"] == "classify-p1" and f["prompt_recommended"] is False and f["prompt_changed_sections"] == ["boundaries"]
    assert set(f["prompt_sections"]) == set(P.load("classify-p1").names())
    assert adapter._prompt_fields(None) == {}
    jf = adapter._judge_prompt_fields(P.resolve_judge().info())
    assert jf["judge_prompt_digest"] == P.default_group_digest() and jf["judge_prompt_recommended"] is True
    assert adapter._judge_prompt_fields(None) == {}
    # 스키마(선택 필드)가 이 값들을 받는다
    doc = L("base.json")
    doc = copy.deepcopy(doc)
    doc["run"]["agent"].update(f)
    doc["run"]["evaluator"].update(jf)
    adapter.validate(doc)


def test_old_results_without_judge_prompt_digest_stay_comparable_with_recommended():
    b, h = L("base.json"), L("head.json")
    assert cp.comparability(b, h)["comparable"] is True                       # 둘 다 기록 없음
    h2 = copy.deepcopy(h)
    h2["run"]["evaluator"]["judge_prompt_digest"] = P.default_group_digest()  # 권장본 지문 = 기록 없는 예전 결과와 같다
    assert cp.comparability(b, h2)["comparable"] is True


def test_different_judge_prompt_digest_is_not_comparable():
    b, h = L("base.json"), copy.deepcopy(L("head.json"))
    h["run"]["evaluator"]["judge_prompt_digest"] = "deadbeefdeadbeef"
    h["run"]["evaluator"]["judge_prompt_changed_sections"] = ["criteria"]
    c = cp.comparability(b, h)
    assert c["comparable"] is False and any("판정 프롬프트가 다름" in r and "criteria" in r for r in c["reasons"])
    b2 = copy.deepcopy(b)
    b2["run"]["evaluator"]["judge_prompt_digest"] = "deadbeefdeadbeef"
    assert cp.comparability(b2, h)["comparable"] is True                      # 같은 사용자 판정 프롬프트끼리는 비교된다


# ---------------------------------------------------------------- CLI
def run_cli(argv, capsys):
    try:
        rc = cli.main(argv)
    except SystemExit as e:
        rc = e.code
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def test_cli_prompt_list_show_render(capsys):
    rc, out, _ = run_cli(["prompt", "list"], capsys)
    assert rc == 0 and P1_DIGEST in out and "classify-p1" in out and P.default_group_digest() in out
    rc, out, _ = run_cli(["prompt", "show", "classify-p1"], capsys)
    assert rc == 0 and out.startswith("#@@ template classify-p1") and "#@@ section log locked" in out
    rc, out, err = run_cli(["prompt", "render", "classify-p1"], capsys)
    assert rc == 0 and "{LOG}" not in out and "ERESOLVE" in out and err == ""


def test_cli_prompt_diff_and_validate(tmp_path, capsys):
    f = tmp_path / "mine.txt"
    f.write_text("#@@ section boundaries\n## boundaries\n- 내 규칙\n\n", encoding="utf-8")
    rc, out, _ = run_cli(["prompt", "diff", "classify-p1", str(f)], capsys)
    assert rc == 0 and "구획 boundaries" in out and "검증되지 않았다" in out
    rc, out, _ = run_cli(["prompt", "validate", "classify-p1", str(f)], capsys)
    assert rc == 0 and "통과" in out and "[프롬프트 안내] 권장 프롬프트가 아닙니다" in out
    bad = tmp_path / "bad.txt"
    bad.write_text("#@@ section output\n바꿈\n", encoding="utf-8")
    rc, out, _ = run_cli(["prompt", "validate", "classify-p1", str(bad)], capsys)
    assert rc == 1 and "잠금" in out
    same = tmp_path / "same.txt"
    same.write_text((P.TEMPLATE_DIR / "classify_p1.txt").read_text(encoding="utf-8"), encoding="utf-8")
    rc, out, _ = run_cli(["prompt", "diff", "classify-p1", str(same)], capsys)
    assert rc == 0 and "권장 프롬프트와 같다" in out
    rc, out, _ = run_cli(["prompt", "validate", "judge", str(tmp_path / "j.txt")], capsys)
    assert rc == 2                                                            # 파일이 없다


def test_cli_prompt_render_refuses_broken_override(tmp_path, capsys):
    f = tmp_path / "bad.txt"
    f.write_text("#@@ section log\nx\n", encoding="utf-8")
    rc, _, err = run_cli(["prompt", "render", "classify-p1", "--override", str(f)], capsys)
    assert rc == 2 and "잠금" in err


def test_cli_run_warns_once_and_passes_resolved_prompts(tmp_path, monkeypatch, capsys):
    seen = {}

    def fake_run(*a, **kw):
        seen.update(kw)
        raise runner.JudgeRunError("테스트: 모델을 부르지 않는다")

    monkeypatch.setattr(runner, "run", fake_run)
    po = tmp_path / "po.txt"
    po.write_text("#@@ section boundaries\n## boundaries\n- 내 규칙\n\n", encoding="utf-8")
    jp = tmp_path / "jp.txt"
    jp.write_text("#@@ section criteria\nMy criteria.\n", encoding="utf-8")
    base = ["run", "--ref", "t", "--model", "m", "--prompt", "classify-p1", "--prompts-dir", str(tmp_path), "--cases", "x.jsonl",
            "--out", str(tmp_path / "o.json"), "--no-trace", "--cross-judge", "none"]
    rc, _, err = run_cli(base + ["--prompt-override", str(po), "--judge-prompt", str(jp)], capsys)
    assert rc == 1 and err.count("[프롬프트 안내]") == 1 and "boundaries" in err and "criteria" in err
    assert seen["prompt_res"].changed == ["boundaries"] and seen["judge_set"].evidence.text == "My criteria."
    assert runner.prompt_digest(seen["prompt_text"]) == seen["prompt_res"].digest != P1_DIGEST
    seen.clear()
    rc, _, err = run_cli(base, capsys)                                         # 권장본이면 안내가 없다
    assert "[프롬프트 안내]" not in err and seen["prompt_res"].recommended and seen["judge_set"].recommended


def test_cli_run_rejects_bad_override_before_any_model_call(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "run", lambda *a, **k: pytest.fail("모델 호출까지 가면 안 된다"))
    bad = tmp_path / "bad.txt"
    bad.write_text("#@@ section log\nx\n", encoding="utf-8")
    base = ["run", "--ref", "t", "--model", "m", "--prompt", "classify-p1", "--prompts-dir", str(tmp_path), "--cases", "x.jsonl", "--no-trace"]
    rc, _, err = run_cli(base + ["--prompt-override", str(bad)], capsys)
    assert rc == 2 and "잠금" in err
    jbad = tmp_path / "jbad.txt"
    jbad.write_text("#@@ section answer_format locked nonl\nAnything.\n", encoding="utf-8")
    rc, _, err = run_cli(base + ["--judge-prompt", str(jbad)], capsys)
    assert rc == 2 and "answer_format" in err
    rc, _, err = run_cli(base + ["--prompt-override", str(tmp_path / "missing.txt")], capsys)
    assert rc == 2
