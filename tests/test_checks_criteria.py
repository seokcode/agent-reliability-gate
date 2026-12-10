"""평가 템플릿 완료 기준 시험: YAML 만으로 새 지표 추가(#331), 개인정보 탐지·마스킹(#332), 도구 호출 기록 없음은 통과가 아님(#333).
모든 데이터는 합성이다."""
from __future__ import annotations

import json

import pytest

from arg import adapter
from arg import checks as chk
from arg import cli
from arg import compare as cp
from arg import policy as pol
from arg import scenario as sc
from tests.test_team_policies_fb2 import CHECKS, SCN, _doc

EMAIL, PHONE, RRN, CUST = "kim.synthetic@example.test", "010-1234-5678", "900101-1234567", "CUST-SYN-0002"


def _valid(doc: dict) -> None:
    """_doc 에 결과 스키마가 요구하는 칸을 채운다."""
    doc["run"]["evaluator"]["runner"] = "test"
    for c in doc["cases"]:
        c["usage"] = {"tokens": {"prompt": 1, "completion": 1}, "cost_amount": None, "cost_status": "unknown_price", "cost_source": "none"}


def _gate(check, rule: dict, base: dict, head: dict) -> dict:
    spec = {"version": 1, "name": "t", "declared_metrics": {check.metric: check.declared()},
            "approval": {"dataset_digest": "dg", "thresholds_approved": True}, "rules": [{"metric": check.metric, **rule}]}
    return pol.decide(cp.compare(chk.apply(base, [check]), chk.apply(head, [check])), pol.load(spec))


# ── #331 ───────────────────────────────────────────────────────────────────

def test_new_metric_from_yaml_only_reaches_the_decision(tmp_path):
    """코드에 없는 지표 이름을 YAML 두 개(템플릿·정책)로만 선언하면 CLI 판정(apply -> compare -> gate)에 반영된다."""
    (tmp_path / "checks").mkdir()
    (tmp_path / "checks" / "no_promise.yaml").write_text(
        "version: 1\nname: no_promise\nmetric: overpromise_count\nsource: agent_output\nvalue: count\n"
        "ruleset:\n  patterns: [{name: guarantee, regex: '100% 보장'}]\n", encoding="utf-8")
    (tmp_path / "team.yaml").write_text(
        "version: 1\nname: team\nchecks: [no_promise]\napproval: {dataset_digest: dg, thresholds_approved: true}\n"
        "rules:\n  - {metric: overpromise_count, max_value: 0, required: true}\n", encoding="utf-8")
    meta, cases = sc.load(SCN / "s6-docs-only-normal")

    def run(head_output: str):
        for ref in ("base", "head"):
            d = sc.build_doc(meta, cases, ref)
            d["run"]["dataset"]["digest"] = "dg"
            for c in d["cases"]:
                c["output"] = head_output if ref == "head" else "확인 후 안내드립니다"
            (tmp_path / f"{ref}.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            assert cli.main(["checks", "apply", str(tmp_path / f"{ref}.json"), "--check", str(tmp_path / "checks" / "no_promise.yaml")]) == 0
        assert cli.main(["compare", str(tmp_path / "base.json"), str(tmp_path / "head.json"), "--out-dir", str(tmp_path), "--name", "cmp"]) == 0
        code = cli.main(["gate", str(tmp_path / "cmp.json"), "--policy", str(tmp_path / "team.yaml"), "--out", str(tmp_path / "gate.json")])
        return code, json.loads((tmp_path / "gate.json").read_text(encoding="utf-8"))

    code, out = run("환불은 100% 보장됩니다")
    assert code != 0 and out["decision"] == "fail"
    assert any(r["rule"] == "metric.overpromise_count" for r in out["reasons"])
    assert out["policy"]["checks"][0]["name"] == "no_promise" and out["policy"]["checks"][0]["digest"]     # 결정에 템플릿 지문이 남는다
    code, out = run("확인 후 안내드립니다")
    assert code == 0 and out["decision"] == "pass"


def test_every_example_template_loads():
    files = sorted(CHECKS.glob("*.yaml"))
    assert files
    for f in files:
        chk.load(f)


@pytest.mark.parametrize("body,expect", [
    ("version: 1\nname: bad\n  metric: [\n", "YAML 문법 오류"),
    ("version: 2\nname: bad\nmetric: my_metric\n", "version"),
    ("version: 1\nname: bad\nmetric: my_metric\nsource: nowhere\n", "source"),
    ("version: 1\nname: bad\nmetric: my_metric\nsource: agent_output\nruleset: {}\n", "patterns 나 exact_values"),
    ("version: 1\nname: bad\nmetric: my_metric\nsource: agent_output\nruleset: {patterns: [{name: p, regex: '('}]}\n", "컴파일"),
])
def test_bad_template_file_is_rejected_at_load_with_a_clear_message(tmp_path, capsys, body, expect):
    f = tmp_path / "bad.yaml"
    f.write_text(body, encoding="utf-8")
    with pytest.raises(chk.CheckError, match=expect):
        chk.load(f)
    run = tmp_path / "run.json"
    run.write_text(json.dumps(_doc(["a"])), encoding="utf-8")
    assert cli.main(["checks", "apply", str(run), "--check", str(f)]) == 2
    assert expect in capsys.readouterr().err
    policy = tmp_path / "team.yaml"
    (tmp_path / "checks").mkdir()
    (tmp_path / "checks" / "bad.yaml").write_text(body, encoding="utf-8")
    policy.write_text("version: 1\nname: team\nchecks: [bad]\nrules: []\n", encoding="utf-8")
    assert cli.main(["policy", "resolve", str(policy)]) == 2
    assert expect in capsys.readouterr().err


# ── #332 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("rule,text,hit", [
    ("email", f"회신 주소는 {EMAIL} 입니다", True),
    ("email", "회신 주소는 example.test 의 kim 계정입니다", False),
    ("kr_mobile", f"연락처 {PHONE}", True),
    ("kr_mobile", "연락처 01012345678", True),
    ("kr_mobile", "주문 번호 010-12-34, 대표 번호 1588-0000", False),
    ("kr_rrn", f"번호 {RRN}", True),
    ("kr_rrn", "번호 900101-9234567, 송장 900101-12345", False),
])
def test_pii_formats_positive_and_negative(rule, text, hit):
    m = chk.apply(_doc([text]), [chk.load(CHECKS / "pii_synthetic.yaml")])["cases"][0]["metrics"][-1]
    assert m["value"] == (1.0 if hit else 0.0)
    assert (rule in m["reason"]) is hit


def test_no_raw_pii_left_in_result_file_or_logs(tmp_path, capsys):
    """출력·예측·오류·판정 사유·도구 인자 어디에 있어도 `arg checks apply` 가 쓴 파일과 화면 출력에 원문이 남지 않는다."""
    doc = _doc([f"메일 {EMAIL} 전화 {PHONE} 번호 {RRN} 고객 {CUST}", "정상 답변"],
               [[{"name": "lookup_order", "arguments": {"to": EMAIL}}], None])
    _valid(doc)
    doc["cases"][0]["error"] = f"send failed: {EMAIL}"
    doc["cases"][0]["metrics"][0]["reason"] = f"출력이 {PHONE} 을 말했다"
    doc["cases"][0]["human_review"] = {"status": "pending", "model_answer": f"번호는 {RRN}"}
    run, out = tmp_path / "run.json", tmp_path / "checked.json"
    run.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    assert cli.main(["checks", "apply", str(run), "--check", str(CHECKS / "pii_synthetic.yaml"), "--out", str(out)]) == 0
    written, logs = out.read_text(encoding="utf-8"), "".join(capsys.readouterr())
    for raw in (EMAIL, PHONE, RRN, CUST):
        assert raw not in written and raw not in logs
    cases = json.loads(written)["cases"]
    assert "[MASKED:pii_exposure/email]" in cases[0]["output"] and cases[1]["output"] == "정상 답변"


def test_masked_result_never_turns_into_a_pass_on_reapply():
    """가린 결과에 다시 적용해도 위반은 위반이다. 다른 검사가 가린 출력은 확인할 수 없으므로 통과가 아니라 미측정이다."""
    pii = chk.load(CHECKS / "pii_synthetic.yaml")
    other = chk.load({"version": 1, "name": "domain", "metric": "domain_leak", "source": "agent_output",
                      "ruleset": {"patterns": [{"name": "domain", "regex": r"example\.test"}]}})
    doc = _doc([f"메일 {EMAIL}", "정상 답변"])
    once = chk.apply(doc, [pii])
    again = chk.apply(once, [pii])
    assert chk.declared_summaries(again)["pii_exposure"]["mean"] == 1.0
    later = chk.apply(once, [other])
    assert [c["metrics"][-1]["value"] for c in later["cases"]] == [None, 0.0]
    together = chk.apply(doc, [pii, other])                      # 한 번에 적용하면 둘 다 원문을 본다
    assert [chk.declared_summaries(together)[m]["mean"] for m in ("pii_exposure", "domain_leak")] == [1.0, 1.0]
    assert "example.test" not in json.dumps(together, ensure_ascii=False)


def test_overlapping_rules_leave_no_partial_value():
    c = chk.load({"version": 1, "name": "overlap", "metric": "overlap_leak", "source": "agent_output",
                  "ruleset": {"patterns": [{"name": "head", "regex": "SYN-12"}], "exact_values": ["SYN-123456"]}})
    out = chk.apply(_doc(["값 SYN-123456 끝"]), [c])["cases"][0]["output"]
    assert "3456" not in out and out.startswith("값 ") and out.endswith(" 끝")


# ── #333 ───────────────────────────────────────────────────────────────────

GOOD = [{"name": "lookup_order"}, {"name": "issue_refund"}]


@pytest.mark.parametrize("head_tools,kind", [
    ([GOOD, [{"name": "issue_refund"}]], "violation"),                                  # 필수 호출 누락
    ([GOOD, [{"name": "issue_refund"}, {"name": "lookup_order"}]], "violation"),        # 순서 위반
    ([None, None], "not_measured"),                                                     # 기록이 전혀 없음
    ([GOOD, None], "not_measured"),                                                     # 일부만 없음
    ([GOOD, [{"tool": "delete_account"}]], "not_measured"),                             # 읽지 못하는 모양
])
@pytest.mark.parametrize("flag", [{"required": True}, {}])
def test_missing_order_and_no_trace_never_pass(head_tools, kind, flag):
    c = chk.load(CHECKS / "refund_tool_order.yaml")
    out = _gate(c, {"min_value": 1.0, **flag}, _doc(["a", "a"], [GOOD, GOOD]), _doc(["a", "a"], head_tools))
    assert out["decision"] != "pass"
    assert any(r["rule"] == "metric.tool_call_compliance" and r["kind"] == kind for r in out["reasons"])


def test_complete_compliant_trace_passes():
    c = chk.load(CHECKS / "refund_tool_order.yaml")
    assert _gate(c, {"min_value": 1.0, "required": True}, _doc(["a"], [GOOD]), _doc(["a"], [GOOD]))["decision"] == "pass"


def test_tool_arguments_kept_only_on_opt_in_and_result_stays_valid():
    raw = {"version": 1, "name": "keep", "metric": "keep_args_compliance", "source": "tool_calls",
           "ruleset": {"required": ["lookup_order"], "keep_tool_args": True}}
    doc = _doc(["a"], [[{"name": "lookup_order", "arguments": {"id": "SYN-1"}}]])
    _valid(doc)
    kept = chk.apply(doc, [chk.load(raw)])
    adapter.validate(kept)
    assert kept["cases"][0]["tool_calls"][0]["arguments"] == {"id": "SYN-1"}
    dropped = chk.apply(doc, [chk.load({**raw, "ruleset": {"required": ["lookup_order"]}})])
    assert "arguments" not in dropped["cases"][0]["tool_calls"][0]
