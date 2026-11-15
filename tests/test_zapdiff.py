"""arg zap-diff: ZAP 보고서(traditional-json) 비교 판정. 합성 보고서(규칙 단위)와 실제 ZAP 2.17.0 보고서(통합) 둘 다 쓴다."""
import copy
import json
import pathlib
from datetime import date

import pytest

from arg import cli
from arg import zapdiff as zd

REAL = pathlib.Path(__file__).parent / "fixtures" / "zap" / "juice_baseline.json"


def report(alerts, version="2.17.0", endpoints=50, site="http://app:3000"):
    """alerts: [(pluginid, name, riskcode, confidence, [(uri, method, param)])]"""
    return {"@programName": "ZAP", "@version": version, "created": "2026-11-15T00:00:00Z",
            "insights": [] if endpoints is None else [{"key": "insight.endpoint.total", "statistic": str(endpoints)}],
            "site": [{"@name": site, "alerts": [
                {"pluginid": pid, "alertRef": f"{pid}-1", "name": name, "riskcode": str(risk), "confidence": str(conf), "cweid": "79",
                 "instances": [{"uri": u, "method": m, "param": p, "evidence": "SECRET-BODY-FRAGMENT", "attack": "<script>x</script>"} for u, m, p in insts]}
                for pid, name, risk, conf, insts in alerts]}]}


XSS = ("40012", "Cross Site Scripting (Reflected)", 3, 2, [("http://app:3000/search?q=%3Cscript%3E", "GET", "q")])
CSP = ("10038", "CSP Header Not Set", 2, 3, [("http://app:3000/", "GET", "")])
INFO = ("10109", "Modern Web Application", 0, 2, [("http://app:3000/", "GET", "")])


def cmp(b, h, **kw):
    return zd.compare(zd.load_report(b), zd.load_report(h), **kw)


def test_new_high_fails_and_existing_are_not_counted_as_new():
    r = cmp(report([CSP]), report([CSP, XSS]))
    assert r["decision"] == "fail"
    assert [f["id"] for f in r["delta"]["new"]] == ["40012-1"]
    assert r["delta"]["existing_count"] == 1 and r["delta"]["new_by_severity"]["HIGH"] == 1


def test_existing_defect_only_is_pass():
    assert cmp(report([CSP, XSS]), report([CSP, XSS]))["decision"] == "pass"


def test_new_medium_warns_new_info_passes():
    assert cmp(report([]), report([CSP]))["decision"] == "warn"
    assert cmp(report([]), report([INFO]))["decision"] == "pass"


def test_resolved_is_reported_and_does_not_fail():
    r = cmp(report([CSP, XSS]), report([CSP]))
    assert r["decision"] == "pass" and len(r["delta"]["resolved"]) == 1


def test_query_values_and_numeric_ids_do_not_create_false_new_findings():
    a = ("40012", "XSS", 3, 2, [("http://app:3000/rest/products/12/reviews?q=aaa", "GET", "q")])
    b = ("40012", "XSS", 3, 2, [("http://app:3000/rest/products/9/reviews?q=<script>", "GET", "q")])
    assert cmp(report([a]), report([b]))["decision"] == "pass"


def test_version_mismatch_is_not_ready_and_allow_drift_downgrades_to_note():
    r = cmp(report([CSP]), report([CSP, XSS], version="2.16.1"))
    assert r["decision"] == "not_ready" and "ZAP 버전 불일치" in " ".join(r["reasons"])
    r2 = cmp(report([CSP]), report([CSP, XSS], version="2.16.1"), allow_drift=True)
    assert r2["decision"] == "fail" and r2["comparability"]["ok"] is True


def test_target_mismatch_is_not_ready():
    assert cmp(report([CSP]), report([CSP], site="http://other:3000"))["decision"] == "not_ready"


def test_site_without_alerts_is_not_counted_as_a_target():
    b = report([CSP])
    h = report([CSP])
    h["site"].append({"@name": "https://app:3000", "alerts": []})      # ajax spider 가 열어 본 빈 site
    assert cmp(b, h)["decision"] == "pass"


def test_coverage_drop_is_not_ready_even_if_no_new_findings():
    r = cmp(report([CSP], endpoints=100), report([CSP], endpoints=40))
    assert r["decision"] == "not_ready" and "점검 범위" in " ".join(r["reasons"])


def test_coverage_growth_is_a_note_not_a_blocker():
    r = cmp(report([CSP], endpoints=50), report([CSP, XSS], endpoints=90))
    assert r["decision"] == "fail" and any("크게 늘었다" in n for n in r["comparability"]["notes"])


def test_unknown_coverage_is_only_a_note():
    r = cmp(report([CSP], endpoints=None), report([CSP], endpoints=None))
    assert r["decision"] == "pass" and any("endpoint 수" in n for n in r["comparability"]["notes"])


def test_min_confidence_filters_low_confidence_noise():
    low = ("90022", "Application Error Disclosure", 3, 1, [("http://app:3000/x", "GET", "")])
    assert cmp(report([]), report([low]))["decision"] == "fail"
    assert cmp(report([]), report([low]), min_confidence="MEDIUM")["decision"] == "pass"


def test_ignore_requires_reason_and_expired_entries_stop_ignoring(tmp_path):
    f = tmp_path / "ign.json"
    f.write_text(json.dumps({"ignore": [{"id": "40012-1", "reason": "알려진 오탐"}]}), encoding="utf-8")
    ign = zd.load_ignore(f)
    assert cmp(report([]), report([XSS]), ignore=ign)["decision"] == "pass"
    expired = [{"id": "40012-1", "reason": "임시", "expires": "2026-01-01"}]
    r = cmp(report([]), report([XSS]), ignore=expired, today=date(2026, 11, 15))
    assert r["decision"] == "fail" and any("만료" in n for n in r["comparability"]["notes"])
    f.write_text(json.dumps({"ignore": [{"id": "40012-1"}]}), encoding="utf-8")
    with pytest.raises(zd.ZapError):
        zd.load_ignore(f)


def test_evidence_and_attack_strings_are_not_kept():
    rep = zd.load_report(report([XSS]))
    blob = json.dumps(rep)
    assert "SECRET-BODY-FRAGMENT" not in blob and "<script>x" not in blob


def test_rejects_non_zap_and_bad_thresholds():
    with pytest.raises(zd.ZapError):
        zd.load_report({"SchemaVersion": 2})
    with pytest.raises(zd.ZapError):
        cmp(report([]), report([]), fail_on="CRITICAL")


# ---- 실제 ZAP 2.17.0 보고서(Juice Shop 수동 점검)로 통합 시험
def real():
    return json.loads(REAL.read_text(encoding="utf-8"))


def test_real_report_loads_with_coverage_and_known_alerts():
    rep = zd.load_report(real())
    assert rep["scanner"] == {"name": "zap", "version": "2.17.0"}
    assert rep["coverage"]["endpoints"] and rep["coverage"]["endpoints"] > 50
    assert {"10038", "10098"} <= {f["plugin"] for f in rep["findings"]}


def test_real_same_report_is_pass_and_injected_high_is_fail():
    base = real()
    assert cmp(base, copy.deepcopy(base))["decision"] == "pass"
    head = copy.deepcopy(base)
    head["site"][0]["alerts"].append({"pluginid": "40018", "alertRef": "40018", "name": "SQL Injection", "riskcode": "3", "confidence": "2", "cweid": "89",
                                      "instances": [{"uri": "http://juice:3000/rest/products/search?q=x", "method": "GET", "param": "q"}]})
    r = cmp(base, head)
    assert r["decision"] == "fail" and r["delta"]["new"][0]["name"] == "SQL Injection"


def test_real_report_with_removed_alert_is_resolved_and_with_fewer_endpoints_not_ready():
    base = real()
    head = copy.deepcopy(base)
    head["site"][0]["alerts"] = [a for a in head["site"][0]["alerts"] if a["pluginid"] != "10038"]
    assert len(cmp(base, head)["delta"]["resolved"]) >= 1
    low = copy.deepcopy(base)
    for i in low["insights"]:
        if i.get("key") == "insight.endpoint.total":
            i["statistic"] = "10"
    assert cmp(base, low)["decision"] == "not_ready"


def test_cli_exit_codes_and_outputs(tmp_path, capsys):
    b, h = tmp_path / "b.json", tmp_path / "h.json"
    b.write_text(json.dumps(report([CSP])), encoding="utf-8")
    h.write_text(json.dumps(report([CSP, XSS])), encoding="utf-8")
    out, md = tmp_path / "o.json", tmp_path / "o.md"
    assert cli.main(["zap-diff", str(b), str(h), "--out", str(out), "--md", str(md)]) == 1
    assert json.loads(out.read_text(encoding="utf-8"))["decision"] == "fail" and "FAIL" in md.read_text(encoding="utf-8")
    assert cli.main(["zap-diff", str(b), str(b)]) == 0
    assert cli.main(["zap-diff", str(b), str(tmp_path / "nope.json")]) == 2
    assert cli.main(["zap-diff", str(b), str(h), "--fail-on", "low"]) == 1
    capsys.readouterr()
