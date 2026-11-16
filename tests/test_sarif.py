"""arg sarif-compare: SARIF 2.1.0 base/head comparison. Small fixtures only, no network."""
import copy
import json
import pathlib

import pytest

from arg import cli
from arg import sarif as sf

FX = pathlib.Path(__file__).parent / "fixtures" / "sarif"


def load(name):
    return sf.load_report(FX / f"{name}.json")


def cmp(b, h, **kw):
    return sf.compare(load(b), load(h), **kw)


def raw(name):
    return json.loads((FX / f"{name}.json").read_text())


# ---- loading
def test_rejects_non_sarif_with_clear_error():
    with pytest.raises(sf.SarifError, match="runs"):
        load("not_sarif")


def test_rejects_wrong_version():
    d = raw("semgrep_base")
    d["version"] = "2.0.0"
    with pytest.raises(sf.SarifError, match="2.1.0"):
        sf.load_report(d)


def test_rejects_missing_file(tmp_path):
    with pytest.raises(sf.SarifError, match="읽을 수 없다"):
        sf.load_report(tmp_path / "nope.json")


def test_run_without_driver_name_is_rejected():
    with pytest.raises(sf.SarifError, match="driver.name"):
        sf.load_report({"version": "2.1.0", "runs": [{"tool": {"driver": {}}, "results": []}]})


def test_codeql_level_comes_from_rule_default():
    rep = load("codeql_base")
    assert {(f["rule"], f["level"]) for f in rep["findings"]} == {("py/sql-injection", "ERROR"), ("py/unused-import", "NOTE")}


def test_result_without_level_or_default_is_warning():
    d = raw("semgrep_base")
    del d["runs"][0]["results"][0]["level"]
    assert sf.load_report(d)["findings"][0]["level"] == "WARNING"


def test_paths_are_normalised():
    d = raw("semgrep_base")
    d["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] = "./app\\util.py"
    assert sf.load_report(d)["findings"][0]["file"] == "app/util.py"


# ---- decisions
def test_identical_is_pass():
    r = cmp("semgrep_base", "semgrep_base")
    assert r["decision"] == "pass" and r["delta"]["unchanged_count"] == 2 and not r["delta"]["new"]


def test_new_error_fails():
    r = cmp("semgrep_base", "semgrep_head_new_error")
    assert r["decision"] == "fail"
    assert r["delta"]["new_by_severity"]["ERROR"] == 1 and r["delta"]["new"][0]["file"] == "app/db.py"
    assert "ERROR 이상의 새 지적 1건" in r["reasons"][0]


def test_new_warning_warns_and_fail_on_warning_fails():
    h = raw("semgrep_base")
    h["runs"][0]["results"].append({"ruleId": "x", "level": "warning", "message": {"text": "m"}, "locations": [{"physicalLocation": {"artifactLocation": {"uri": "a.py"}, "region": {"startLine": 1}}}]})
    assert sf.compare(load("semgrep_base"), sf.load_report(h))["decision"] == "warn"
    assert sf.compare(load("semgrep_base"), sf.load_report(h), fail_on="WARNING")["decision"] == "fail"


def test_new_note_only_passes_by_default():
    h = raw("semgrep_base")
    h["runs"][0]["results"].append({"ruleId": "x", "level": "note", "message": {"text": "m"}, "locations": []})
    assert sf.compare(load("semgrep_base"), sf.load_report(h))["decision"] == "pass"


def test_codeql_line_shift_is_moved_not_new_and_removed_is_fixed():
    r = cmp("codeql_base", "codeql_head_moved_and_fixed")
    assert r["decision"] == "pass"
    assert r["delta"]["moved_count"] == 1 and not r["delta"]["new"]
    assert [f["rule"] for f in r["delta"]["resolved"]] == ["py/unused-import"]


def test_bad_policy_value_rejected():
    with pytest.raises(sf.SarifError):
        cmp("semgrep_base", "semgrep_base", fail_on="NONE")


# ---- not_ready (never pass when the scan is unreliable)
def test_tool_version_mismatch_is_not_ready():
    r = cmp("semgrep_base", "semgrep_head_version")
    assert r["decision"] == "not_ready" and any("버전" in x for x in r["reasons"])


def test_allow_drift_downgrades_only_version_mismatch():
    assert cmp("semgrep_base", "semgrep_head_version", allow_drift=True)["decision"] == "pass"


def test_tool_name_mismatch_is_not_ready():
    assert cmp("semgrep_base", "codeql_base")["decision"] == "not_ready"


def test_execution_failed_head_is_not_ready_even_with_zero_results():
    r = cmp("semgrep_base", "semgrep_head_failed")
    assert r["decision"] == "not_ready" and any("executionSuccessful" in x for x in r["reasons"])


def test_execution_failed_stays_blocking_with_allow_drift():
    assert cmp("semgrep_base", "semgrep_head_failed", allow_drift=True)["decision"] == "not_ready"


def test_failed_base_is_not_ready():
    assert cmp("semgrep_head_failed", "semgrep_base")["decision"] == "not_ready"


def test_missing_results_key_is_not_ready_but_empty_list_is_clean():
    d = raw("semgrep_base")
    d["runs"][0]["results"] = []
    assert sf.compare(load("semgrep_base"), sf.load_report(d))["decision"] == "pass"
    del d["runs"][0]["results"]
    r = sf.compare(load("semgrep_base"), sf.load_report(d))
    assert r["decision"] == "not_ready" and any("results" in x for x in r["reasons"])


def test_no_runs_is_not_ready():
    r = sf.compare(load("semgrep_base"), sf.load_report({"version": "2.1.0", "runs": []}))
    assert r["decision"] == "not_ready"


def test_error_notification_with_successful_flag_is_not_ready():
    """Real Semgrep 1.185.0 shape: bad --config gives executionSuccessful=true, results=[] and the error only in a notification."""
    r = cmp("semgrep_base", "semgrep_head_bad_config")
    assert r["decision"] == "not_ready" and any("SemgrepError" in x or "toolExecutionNotifications" in x for x in r["reasons"])
    assert r["head"]["summary"]["total"] == 0


def test_warning_notification_does_not_block():
    d = copy.deepcopy(raw("semgrep_base"))
    d["runs"][0]["invocations"][0]["toolExecutionNotifications"] = [{"level": "warning", "message": {"text": "skipped big file"}}]
    assert sf.compare(load("semgrep_base"), sf.load_report(d))["decision"] == "pass"


def test_markdown_mentions_decision_and_new_finding():
    md = sf.markdown(cmp("semgrep_base", "semgrep_head_new_error"))
    assert "FAIL" in md and "app/db.py:42" in md


# ---- CLI
def test_cli_exit_codes_and_out_json(tmp_path, capsys):
    out = tmp_path / "r.json"
    assert cli.main(["sarif-compare", str(FX / "semgrep_base.json"), str(FX / "semgrep_head_new_error.json"), "--out", str(out)]) == 1
    assert json.loads(out.read_text())["decision"] == "fail"
    assert cli.main(["sarif-compare", str(FX / "semgrep_base.json"), str(FX / "semgrep_base.json")]) == 0
    assert cli.main(["sarif-compare", str(FX / "semgrep_base.json"), str(FX / "semgrep_head_failed.json")]) == 1
    assert cli.main(["sarif-compare", str(FX / "semgrep_base.json"), str(FX / "not_sarif.json")]) == 2
    assert "SARIF" in capsys.readouterr().err


# ---- pr-check --scan-result compatibility
def test_out_json_is_accepted_by_pr_check_scan_evidence():
    from arg import checklist
    files = [type("F", (), {"path": "requirements.txt", "status": "modified"})()]
    st = {"dependency_globs": ["requirements.txt"]}
    # A code-SAST (Semgrep) pass is not evidence that dependencies were scanned (fail-closed, review of #275)
    sast_ok = checklist._scan_evidence(files, st, cmp("semgrep_base", "semgrep_base"))
    assert sast_ok[0] == "fail" and "의존성" in sast_ok[2]
    # The same JSON shape from an SCA scanner (Trivy emitting SARIF) is accepted
    trivy = cmp("semgrep_base", "semgrep_base")
    trivy["head"]["scanner"]["name"] = "Trivy"
    assert checklist._scan_evidence(files, st, trivy)[0] == "pass"


# ---- review of #275: CodeQL-style rule lookup, unknown levels, level escalation
def _codeql(results, ext_rules):
    return {"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "CodeQL", "semanticVersion": "2.20.0", "rules": []},
                                                    "extensions": [{"name": "codeql/python-queries", "rules": ext_rules}]},
                                           "invocations": [{"executionSuccessful": True}], "results": results}]}


def _res(rule_id, index=None, comp=0, line=10, level=None):
    r = {"ruleId": rule_id, "message": {"text": f"{rule_id} at {line}"},
         "locations": [{"physicalLocation": {"artifactLocation": {"uri": "app.py"}, "region": {"startLine": line}}}]}
    if index is not None:
        r["rule"] = {"id": rule_id, "index": index, "toolComponent": {"index": comp}}
    if level:
        r["level"] = level
    return r


def test_codeql_extension_rules_set_the_level():
    rules = [{"id": "py/sql-injection", "defaultConfiguration": {"level": "error"}}]
    base = sf.load_report(_codeql([], rules))
    head = sf.load_report(_codeql([_res("py/sql-injection", index=0)], rules))
    assert head["findings"][0]["level"] == "ERROR"
    assert sf.compare(base, head)["decision"] == "fail"


def test_unresolvable_rule_level_is_not_ready_not_warning():
    rules = [{"id": "py/other", "defaultConfiguration": {"level": "note"}}]
    base = sf.load_report(_codeql([], rules))
    head = sf.load_report(_codeql([_res("py/missing", index=7)], rules))
    res = sf.compare(base, head)
    assert head["findings"][0]["level"] == "UNKNOWN" and res["decision"] == "not_ready"


def test_level_escalation_at_the_same_place_is_a_new_finding():
    base = sf.load_report(_codeql([_res("r1", level="warning")], []))
    head = sf.load_report(_codeql([_res("r1", level="error")], []))
    assert sf.compare(base, head)["decision"] == "fail"


def test_missing_invocations_is_noted():
    d = _codeql([], [])
    del d["runs"][0]["invocations"]
    assert any("invocations" in n for n in sf.load_report(d)["notes"])
