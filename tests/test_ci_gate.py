"""#193: CI uploads base/head results, the server compares and decides; the job exits with the server's decision."""
import json
import pathlib

import pytest

from arg import ci_gate as cg, cli

FX = pathlib.Path(__file__).parent / "fixtures"


class FakeServer:
    def __init__(self, decision="fail", fail_at=None):
        self.calls, self.decision, self.fail_at = [], decision, fail_at

    def __call__(self, method, path, body):
        self.calls.append((method, path, body))
        if self.fail_at and self.fail_at in path:
            return 403, {"detail": "nope"}
        if path.endswith("/runs"):
            return 202, {"id": f"run-{body['ref']}"}
        if path.endswith("/result"):
            return 200, {"status": "succeeded"}
        if path.endswith("/comparisons"):
            return 201, {"id": "cmp-1", "result": {"comparison": {"comparability": {"comparable": True}, "advisory": ["x"],
                                                                  "delta": [{"name": "correctness", "base": 0.97, "head": 0.83,
                                                                             "change": -13.9, "change_kind": "pp", "within_noise": False}]}}}
        if path.endswith("/decision"):
            return 201, {"id": "dec-1", "decision": self.decision, "exit_code": 1 if self.decision in ("fail", "not_ready") else 0,
                         "approved": True, "reasons": [{"rule": "metric.correctness", "severity": "fail", "message": "-13.9%p", "enforced": True}]}
        return 404, {}


def _docs():
    d = json.loads((FX / "base.json").read_text(encoding="utf-8"))
    return d, json.loads((FX / "head.json").read_text(encoding="utf-8"))


def test_evaluate_uploads_both_as_external_runs_then_decides_on_the_server():
    srv = FakeServer()
    base, head = _docs()
    res = cg.evaluate(srv, "pr-gate", "ds-1", "pol-1", base, head)
    runs = [b for m, p, b in srv.calls if p.endswith("/runs")]
    assert [r["ref"] for r in runs] == ["base", "head"] and all(r["execute"] is False for r in runs)
    assert ("POST", "/v1/projects/pr-gate/comparisons", {"base_run_id": "run-base", "head_run_id": "run-head"}) in srv.calls
    assert res["decision"] == "fail" and res["exit_code"] == 1 and res["ids"]["decision"] == "dec-1"


def test_server_error_is_reported_not_swallowed():
    base, head = _docs()
    with pytest.raises(cg.CiGateError, match="HTTP 403"):
        cg.evaluate(FakeServer(fail_at="/comparisons"), "p", "d", "pol", base, head)


def test_markdown_shows_change_with_unit_and_enforced_reasons():
    base, head = _docs()
    md = cg.markdown(cg.evaluate(FakeServer(), "p", "d", "pol", base, head), "https://arg.example", "p", "a" * 40, "b" * 40)
    assert "**ARG PR 평가: FAIL**" in md and "| correctness | 0.97 | 0.83 | -13.90%p | 밖 |" in md
    assert "`metric.correctness`" in md


def test_cli_requires_token_and_https(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ARG_API_TOKEN", raising=False)
    args = ["ci-gate", "--api", "https://arg.example", "--project", "p", "--dataset-id", "d", "--policy-id", "pol",
            "--base", str(FX / "base.json"), "--head", str(FX / "head.json")]
    assert cli.main(args) == 2
    monkeypatch.setenv("ARG_API_TOKEN", "t" * 20)
    args[2] = "http://arg.example"
    assert cli.main(args) == 2


def test_cli_exit_code_follows_server_decision(tmp_path, monkeypatch):
    monkeypatch.setenv("ARG_API_TOKEN", "t" * 20)
    monkeypatch.setattr(cg, "http_client", lambda api, token: FakeServer("warn"))
    out, md = tmp_path / "gate.json", tmp_path / "gate.md"
    rc = cli.main(["ci-gate", "--api", "https://arg.example", "--project", "p", "--dataset-id", "d", "--policy-id", "pol",
                   "--base", str(FX / "base.json"), "--head", str(FX / "head.json"), "--out", str(out), "--md", str(md)])
    assert rc == 0 and json.loads(out.read_text())["decision"] == "warn" and md.read_text().startswith("**ARG PR 평가: WARN**")


@pytest.mark.parametrize("decision,flag,expected", [("not_ready", False, 1), ("not_ready", True, 0), ("fail", True, 1), ("fail", False, 1),
                                                      ("pass", True, 0), ("warn", True, 0)])
def test_allow_not_ready_only_releases_not_ready_and_is_off_by_default(tmp_path, monkeypatch, decision, flag, expected):
    """0단계(보고만) 옵션: 승인 전이라 not_ready 인 결정만 종료 코드 0 으로 둔다. fail(하락 규칙 위반)은 풀리지 않고, 옵션을 안 주면 그대로 막는다."""
    monkeypatch.setenv("ARG_API_TOKEN", "t" * 20)
    monkeypatch.setattr(cg, "http_client", lambda api, token: FakeServer(decision))
    args = ["ci-gate", "--api", "https://arg.example", "--project", "p", "--dataset-id", "d", "--policy-id", "pol",
            "--base", str(FX / "base.json"), "--head", str(FX / "head.json")]
    assert cli.main(args + (["--allow-not-ready"] if flag else [])) == expected


def test_server_with_a_different_result_schema_is_reported_as_skew_before_uploading():
    from arg import adapter
    class Old(FakeServer):
        def __call__(self, method, path, body):
            if path == "/healthz":
                return 200, {"status": "ok", "result_schema": "000000000000"}
            return super().__call__(method, path, body)
    srv, (base, head) = Old(), _docs()
    with pytest.raises(cg.ServerSkew, match="재배포"):
        cg.evaluate(srv, "p", "d", "pol", base, head)
    assert not any(p.endswith("/result") for _, p, _ in srv.calls)             # 올리기 전에 멈춘다
    assert adapter.schema_digest() != "000000000000"


def test_matching_schema_digest_passes_preflight():
    from arg import adapter
    class Same(FakeServer):
        def __call__(self, method, path, body):
            if path == "/healthz":
                return 200, {"status": "ok", "result_schema": adapter.schema_digest()}
            return super().__call__(method, path, body)
    base, head = _docs()
    assert cg.evaluate(Same(), "p", "d", "pol", base, head)["decision"] == "fail"


def test_invalid_local_result_is_a_ci_error_not_skew():
    base, head = _docs()
    head = {**head, "schema_version": 123}
    with pytest.raises(cg.CiGateError) as ei:
        cg.evaluate(FakeServer(), "p", "d", "pol", base, head)
    assert not isinstance(ei.value, cg.ServerSkew) and "스키마에 맞지 않는다" in str(ei.value)


def test_old_server_422_gets_a_redeploy_hint():
    class Reject(FakeServer):
        def __call__(self, method, path, body):
            if path.endswith("/result"):
                return 422, {"detail": "결과가 arg-result 스키마에 맞지 않아"}
            return super().__call__(method, path, body)
    base, head = _docs()
    with pytest.raises(cg.CiGateError, match="서버 재배포가 필요"):
        cg.evaluate(Reject(), "p", "d", "pol", base, head)
