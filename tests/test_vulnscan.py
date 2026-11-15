"""취약점 스캐너 어댑터(이슈 #150): 보고서 읽기, base/head 변화 판정, 스캐너가 보지 못한 것(not_ready), 실행 래퍼, PR 점검 연결.
고정 데이터는 11/3 실제 Trivy v0.76.1 + 실제 DB 출력에서 줄여 만든 것이다(경로 제거). 스캐너·모델 호출 없음."""
import copy
import json
import pathlib
import subprocess

import pytest

from arg import checklist as ck, diffparse, vulnscan as vs
from arg.cli import main
from tests.test_checklist import item, mkdiff

FX = pathlib.Path(__file__).resolve().parent / "fixtures" / "trivy"


def rep(name):
    return vs.load_report(FX / f"{name}.json")


# ---------------------------------------------------------------- 보고서 읽기
def test_load_report_normalizes_real_trivy_output():
    r = rep("base")
    assert r["scanner"] == {"name": "trivy", "version": "0.76.1", "verification": None}     # 서명 검증 기록이 없는 보고서(#181)
    assert r["coverage"]["ecosystems"] == ["npm", "pip"] and r["coverage"]["packages"] == 7
    assert r["db"]["updated_at"].startswith("2026-11-03")
    s = vs.summarize(r)
    assert s["by_severity"]["CRITICAL"] == 1 and s["by_severity"]["LOW"] >= 1 and s["total"] == 4
    cert = next(v for v in vs.vulns(r) if v["package"] == "certifi")
    assert cert["severity"] == "CRITICAL" and cert["fixed"] == "2026.10.18" and cert["source"] == "ghsa" and cert["ecosystem"] == "pip"


@pytest.mark.parametrize("bad", [{"SchemaVersion": 1, "ArtifactName": "x"}, {"hello": 1}, []])
def test_non_trivy_documents_are_rejected(bad):
    with pytest.raises(vs.ScanError, match="SchemaVersion 2"):
        vs.load_report(bad)


def test_unreadable_report_is_a_clear_error(tmp_path):
    with pytest.raises(vs.ScanError, match="읽을 수 없다"):
        vs.load_report(tmp_path / "missing.json")


def test_report_without_results_is_valid_but_has_zero_coverage():
    r = vs.load_report({"SchemaVersion": 2, "ArtifactName": "x", "ArtifactType": "filesystem", "Trivy": {"Version": "0.76.1"}})
    assert r["coverage"] == {"ecosystems": [], "targets": 0, "packages": 0} and vs.summarize(r)["total"] == 0


# ---------------------------------------------------------------- 변화 판정
def test_new_high_vulnerabilities_warn_and_list_what_is_new():
    res = vs.compare(rep("base"), rep("head_add"))
    assert res["decision"] == "warn" and res["comparability"]["ok"]
    new = res["delta"]["new"]
    assert {v["package"] for v in new} == {"urllib3"} and res["delta"]["new_by_severity"]["HIGH"] == 2
    assert [v["severity"] for v in new] == sorted((v["severity"] for v in new), key=vs.RANK.get)        # 심각한 것부터
    assert res["delta"]["resolved"] == []


def test_fixing_the_critical_passes_and_reports_it_as_resolved():
    res = vs.compare(rep("base"), rep("head_fix"))
    assert res["decision"] == "pass" and res["delta"]["resolved_by_severity"]["CRITICAL"] == 1 and res["delta"]["new"] == []


def test_a_new_critical_fails_and_thresholds_are_configurable():
    base, head = rep("base"), rep("head_add")
    head["targets"][-1]["vulnerabilities"].append({"id": "GHSA-new", "package": "urllib3", "installed": "1.24.1", "fixed": None, "severity": "CRITICAL",
                                                   "status": "affected", "title": "", "source": "ghsa"})
    assert vs.compare(base, head)["decision"] == "fail"
    assert vs.compare(base, head, fail_on="HIGH")["decision"] == "fail"
    head2 = rep("head_add")
    assert vs.compare(base, head2, fail_on="HIGH")["decision"] == "fail"                 # HIGH 이상이면 FAIL
    assert vs.compare(base, head2, warn_on="CRITICAL")["decision"] == "pass"             # HIGH 는 경고도 아님
    with pytest.raises(vs.ScanError, match="fail_on"):
        vs.compare(base, head2, fail_on="SEVERE")


def test_only_fixed_ignores_vulnerabilities_without_a_fix():
    base, head = rep("base"), rep("head_add")
    for v in head["targets"][-1]["vulnerabilities"]:
        v["fixed"] = None
    assert vs.compare(base, head, only_fixed=True)["delta"]["new"] == []
    assert vs.compare(base, head, only_fixed=False)["delta"]["new"] != []


def test_vulnerabilities_present_in_both_are_not_the_prs_responsibility():
    res = vs.compare(rep("base"), rep("base"))
    assert res["decision"] == "pass" and res["delta"]["new"] == [] and res["delta"]["resolved"] == []


# ---------------------------------------------------------------- 스캐너가 보지 못한 것 -> not_ready (모르면 통과시키지 않는다)
def test_different_database_dates_make_the_result_not_ready_unless_allowed():
    base, head = rep("base"), rep("head_add")
    head["db"] = dict(head["db"], updated_at="2026-11-04T01:30:30Z")
    res = vs.compare(base, head)
    assert res["decision"] == "not_ready" and not res["comparability"]["ok"] and any("DB 시점이 다르다" in n for n in res["comparability"]["notes"])
    assert vs.compare(base, head, allow_db_drift=True)["decision"] == "warn"            # 주의로만 표시하면 변화 판정이 살아난다


def test_unknown_database_date_is_not_ready():
    head = rep("head_add")
    head["db"] = None
    res = vs.compare(rep("base"), head)
    assert res["decision"] == "not_ready" and any("DB 시점을 알 수 없다" in n for n in res["comparability"]["notes"])


def test_different_scanner_versions_are_not_comparable():
    head = rep("head_add")
    head["scanner"] = {"name": "trivy", "version": "0.77.0"}
    assert vs.compare(rep("base"), head)["decision"] == "not_ready"


def test_losing_an_ecosystem_or_missing_an_expected_one_is_not_ready():
    base, head = rep("base"), rep("head_add")
    head["targets"] = [t for t in head["targets"] if t["type"] != "pip"]
    head["coverage"] = {"ecosystems": ["npm"], "targets": 1, "packages": 3}
    res = vs.compare(base, head)
    assert res["decision"] == "not_ready" and any("head 에서 스캔되지 않은 생태계" in n for n in res["comparability"]["notes"])
    res2 = vs.compare(rep("base"), rep("base"), expect=["pip", "npm", "go"])
    assert res2["decision"] == "not_ready" and any("['go']" in n for n in res2["comparability"]["notes"])
    assert vs.compare(rep("base"), rep("base"), expect=["pip", "npm"])["decision"] == "pass"


def test_unrecognized_dependency_files_and_empty_scans_block_the_verdict():
    head = rep("head_fix")
    head["unscanned_files"] = ["requirements.lock"]
    res = vs.compare(rep("base"), head)
    assert res["decision"] == "not_ready" and any("인식하지 못한 의존성 파일" in n for n in res["comparability"]["notes"])
    empty = vs.load_report({"SchemaVersion": 2, "ArtifactName": "x", "Trivy": {"Version": "0.76.1"}, "_arg": {"db": rep("base")["db"]}})
    r2 = vs.compare(rep("base"), empty)
    assert r2["decision"] == "not_ready" and any("0개" in n for n in r2["comparability"]["notes"])


def test_find_unscanned_flags_lock_like_files_the_scanner_did_not_read(tmp_path):
    (tmp_path / "requirements.lock").write_text("a==1\n", encoding="utf-8")
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "package-lock.json").write_text("{}", encoding="utf-8")
    (tmp_path / "node_modules" / "x").mkdir(parents=True)
    (tmp_path / "node_modules" / "x" / "package-lock.json").write_text("{}", encoding="utf-8")
    (tmp_path / "README.md").write_text("x", encoding="utf-8")
    assert vs.find_unscanned(tmp_path, {"frontend/package-lock.json"}) == ["requirements.lock"]
    assert vs.find_unscanned(tmp_path, {"frontend/package-lock.json", "requirements.lock"}) == []


# ---------------------------------------------------------------- 보고서 문구
def test_markdown_states_policy_new_items_and_the_limits():
    md = vs.markdown(vs.compare(rep("base"), rep("head_add")))
    assert "판정 WARN" in md and "urllib3" in md and "수정 1.24.2" in md and "안전을 뜻하지 않습니다" in md
    nr = vs.compare(rep("base"), rep("head_add"))
    nr["comparability"]["notes"].append("테스트 주의")
    assert "테스트 주의" in vs.markdown(nr)


# ---------------------------------------------------------------- 실행 래퍼: 셸 없이, 명시한 경로로
class FakeProc:
    returncode = 0
    stderr = ""


def test_run_scan_builds_an_argv_without_a_shell_and_attaches_db_and_unscanned(tmp_path, monkeypatch):
    target = tmp_path / "repo"
    target.mkdir()
    (target / "requirements.lock").write_text("a==1\n", encoding="utf-8")
    cache = tmp_path / "cache" / "db"
    cache.mkdir(parents=True)
    (cache / "metadata.json").write_text(json.dumps({"Version": 2, "UpdatedAt": "2026-11-03T01:30:30Z", "DownloadedAt": "2026-11-03T06:44:27Z"}), encoding="utf-8")
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"], seen["kw"] = argv, kw
        out = pathlib.Path(argv[argv.index("--output") + 1])
        out.write_text(json.dumps({"SchemaVersion": 2, "Trivy": {"Version": "0.76.1"}, "ArtifactName": "repo", "ArtifactType": "filesystem", "Results": []}), encoding="utf-8")
        return FakeProc()
    monkeypatch.setattr(subprocess, "run", fake_run)
    out = tmp_path / "o" / "r.json"
    r = vs.run_scan("C:/tools/trivy.exe; rm -rf /", str(target), str(out), "fs", str(tmp_path / "cache"), True)
    argv = seen["argv"]
    assert isinstance(argv, list) and argv[0] == "C:/tools/trivy.exe; rm -rf /"          # 문자열이 셸에 해석되지 않고 하나의 인자로 전달된다
    assert not seen["kw"].get("shell") and seen["kw"]["env"]["TRIVY_DISABLE_TELEMETRY"] == "1"
    assert "--skip-db-update" in argv and argv[argv.index("--cache-dir") + 1] == str(tmp_path / "cache") and argv[-1] == str(target)
    assert argv[argv.index("--file-patterns") + 1] == "pip:requirements.*\\.lock"          # 기본으로 requirements.lock 이름을 알려 준다
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["_arg"]["db"]["updated_at"] == "2026-11-03T01:30:30Z" and saved["_arg"]["unscanned_files"] == ["requirements.lock"]
    assert r["unscanned_files"] == ["requirements.lock"] and r["db"]["updated_at"] == "2026-11-03T01:30:30Z"


def test_run_scan_reports_scanner_failure_and_bad_kind(tmp_path, monkeypatch):
    class Bad:
        returncode = 1
        stderr = "FATAL db missing"
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: Bad())
    with pytest.raises(vs.ScanError, match="실패했다.*FATAL db missing"):
        vs.run_scan("trivy", str(tmp_path), str(tmp_path / "o.json"))
    with pytest.raises(vs.ScanError, match="kind"):
        vs.run_scan("trivy", str(tmp_path), str(tmp_path / "o.json"), kind="registry")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("no such file")))
    with pytest.raises(vs.ScanError, match="실행하지 못했다"):
        vs.run_scan("nope", str(tmp_path), str(tmp_path / "o.json"))


# ---------------------------------------------------------------- CLI
def test_cli_scan_compare_exit_codes_and_outputs(tmp_path):
    out, md = tmp_path / "r.json", tmp_path / "r.md"
    assert main(["scan-compare", str(FX / "base.json"), str(FX / "head_fix.json"), "--out", str(out), "--md", str(md)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["decision"] == "pass" and "취약점 변화" in md.read_text(encoding="utf-8")
    assert main(["scan-compare", str(FX / "base.json"), str(FX / "head_add.json"), "--fail-on", "HIGH"]) == 1
    assert main(["scan-compare", str(FX / "base.json"), str(FX / "head_add.json"), "--expect", "pip,npm,go"]) == 1          # not_ready
    assert main(["scan-compare", str(FX / "base.json"), str(tmp_path / "missing.json")]) == 2


# ---------------------------------------------------------------- PR 점검 연결
DEPS = mkdiff("requirements.lock", ["urllib3==1.24.1"])


def test_dependency_change_without_a_scan_result_warns_and_without_deps_is_not_applicable():
    res = ck.run(diffparse.parse(DEPS), ck.load())
    it = item(res, "supply_chain_vuln_delta")
    assert it["status"] == "fail" and it["severity"] == "warn" and "--scan-result" in it["note"] and res["decision"] == "warn"
    res2 = ck.run(diffparse.parse(mkdiff("src/a.py", ["x = 1"])), ck.load())
    assert item(res2, "supply_chain_vuln_delta")["status"] == "na"
    assert res2["domains"]["supply_chain"]["na"] == 1


@pytest.mark.parametrize("decision,status,sev,overall", [("pass", "pass", "warn", "pass"), ("warn", "fail", "warn", "warn"), ("fail", "fail", "fail", "fail"), ("not_ready", "fail", "warn", "warn")])
def test_scan_decision_is_reflected_in_the_pr_check(decision, status, sev, overall):
    scan = vs.compare(rep("base"), rep("head_add"))
    scan["decision"] = decision
    res = ck.run(diffparse.parse(DEPS), ck.load(), scan_result=scan)
    it = item(res, "supply_chain_vuln_delta")
    assert (it["status"], it["severity"], res["decision"]) == (status, sev, overall)
    assert res["scan_result"] == {"decision": decision}


def test_pr_check_cli_accepts_scan_result(tmp_path):
    diff = tmp_path / "d.diff"
    diff.write_text(DEPS, encoding="utf-8")
    scan = tmp_path / "scan.json"
    scan.write_text(json.dumps(vs.compare(rep("base"), rep("head_fix"))), encoding="utf-8")
    out = tmp_path / "o.json"
    assert main(["pr-check", "--diff", str(diff), "--scan-result", str(scan), "--out", str(out), "--root", str(tmp_path)]) == 0
    assert item(json.loads(out.read_text(encoding="utf-8")), "supply_chain_vuln_delta")["status"] == "pass"


def test_vulnscan_is_not_importable_from_server_side_modules():
    """스캐너를 실행하는 모듈은 서버 경로(api, executor, db …)가 가져오지 않는다."""
    import ast
    arg = pathlib.Path(__file__).resolve().parents[1] / "arg"
    server = [*sorted((arg / "api").glob("*.py")), arg / "executors.py", arg / "executor.py", arg / "job_entry.py", arg / "runner.py", arg / "policy.py", *sorted((arg / "db").glob("*.py"))]
    for p in server:
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else ([n.module or ""] + [a.name for a in n.names] if isinstance(n, ast.ImportFrom) else [])
            assert not any("vulnscan" in x for x in names), f"{p.name} 이 vulnscan 을 가져온다"
