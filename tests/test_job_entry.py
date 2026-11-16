"""평가 Job 진입점 시험: 데이터셋 지문 검증, 업로드 본문, 실패 처리, 비밀값 가리기. 모델 호출은 하지 않는다(cmd_run 을 대체)."""
import json
import pathlib

import pytest

from arg import common as ac
from arg import job_entry as je

ROOT = pathlib.Path(__file__).resolve().parents[1]
CASES = ROOT / "data" / "ci" / "ci_failure_cases.jsonl"
FX = ROOT / "tests" / "fixtures"


@pytest.fixture
def digest():
    return ac.cases_digest(CASES)


def test_fetch_dataset_accepts_matching_digest_and_rejects_mismatch(tmp_path, digest):
    got = je.fetch_dataset(str(CASES), tmp_path, digest)
    assert got.read_bytes() == CASES.read_bytes()
    with pytest.raises(je.JobError, match="지문이 승인된 값과 다르다"):
        je.fetch_dataset(CASES.as_uri(), tmp_path, "0000deadbeef0000")          # 승인되지 않은 내용으로는 평가하지 않는다


def test_fetch_dataset_rejects_bad_sources(tmp_path, digest):
    with pytest.raises(je.JobError, match="허용하지 않는"):
        je.fetch_dataset("ftp://example.invalid/x.jsonl", tmp_path, digest)
    with pytest.raises(je.JobError, match="허용하지 않는"):
        je.fetch_dataset("http://example.invalid/x.jsonl", tmp_path, digest)     # 평문 http 는 받지 않는다
    with pytest.raises(je.JobError, match="찾을 수 없다"):
        je.fetch_dataset(str(tmp_path / "missing.jsonl"), tmp_path, digest)
    with pytest.raises(je.JobError, match="비어"):
        je.fetch_dataset("", tmp_path, digest)
    broken = tmp_path / "broken.jsonl"
    broken.write_text("not json\n", encoding="utf-8")
    with pytest.raises(je.JobError, match="읽을 수 없다"):
        je.fetch_dataset(str(broken), tmp_path, digest)


def test_redact_hides_secrets():
    assert je.redact("키 sk-abcdef123456 가 노출", ["sk-abcdef123456", ""]) == "키 *** 가 노출"
    assert je.redact("짧은 값 abc", ["abc"]) == "짧은 값 abc"      # 6자 미만은 오탐 방지로 건드리지 않는다


class Capture:
    def __init__(self, code=200):
        self.bodies, self.code = [], code

    def __call__(self, api_url, token, project, run_id, body, timeout=60):
        self.bodies.append((api_url, token, project, run_id, body))
        return self.code


def _env(monkeypatch, tmp_path, digest, **over):
    base = {"ARG_RUN_ID": "run-1", "ARG_PROJECT": "p1", "ARG_API_URL": "http://api.invalid", "ARG_API_TOKEN": "job-token-123456",
            "ARG_MODEL": "solar-mini4", "ARG_PROMPT_ID": "ci_full", "ARG_DATASET_URI": str(CASES), "ARG_DATASET_DIGEST": digest,
            "ARG_OUT_DIR": str(tmp_path / "out")}
    base.update(over)
    for k, v in base.items():
        monkeypatch.setenv(k, v)


def test_job_success_uploads_result(monkeypatch, tmp_path, digest):
    _env(monkeypatch, tmp_path, digest)
    cap = Capture()
    monkeypatch.setattr(je, "upload", cap)
    from arg import cli

    def fake_cmd_run(ns):            # 모델 호출 없이 결과 파일만 만든다
        pathlib.Path(ns.out).write_text((FX / "base.json").read_text(encoding="utf-8"), encoding="utf-8")
        assert ns.judge == "none" and ns.cases.endswith("cases.jsonl") and ns.run_id == "run-1"

    monkeypatch.setattr(cli, "cmd_run", fake_cmd_run)
    assert je.main([]) == 0
    _, token, project, run_id, body = cap.bodies[0]
    assert (token, project, run_id) == ("job-token-123456", "p1", "run-1")
    assert body["status"] == "succeeded" and body["result"]["run"] and body["artifact_uri"].startswith("file:")


def test_job_failure_paths_upload_failed_without_secrets(monkeypatch, tmp_path, digest):
    _env(monkeypatch, tmp_path, digest, ARG_DATASET_DIGEST="ffffffffffffffff")       # 지문 불일치
    cap = Capture()
    monkeypatch.setattr(je, "upload", cap)
    assert je.main([]) == 1
    assert cap.bodies[0][4]["status"] == "failed" and "지문" in cap.bodies[0][4]["error"]
    # 평가 중 예외: 메시지에 토큰이 섞여 있어도 가려진다
    _env(monkeypatch, tmp_path, digest)
    from arg import cli

    def boom(ns):
        raise RuntimeError("호출 실패 job-token-123456 가 응답에 포함됨")

    monkeypatch.setattr(cli, "cmd_run", boom)
    cap2 = Capture()
    monkeypatch.setattr(je, "upload", cap2)
    assert je.main([]) == 1
    err = cap2.bodies[0][4]["error"]
    assert "job-token-123456" not in err and "***" in err and "RuntimeError" in err


def test_job_upload_failure_returns_2_and_missing_config(monkeypatch, tmp_path, digest, capsys):
    _env(monkeypatch, tmp_path, digest, ARG_DATASET_DIGEST="ffffffffffffffff")
    monkeypatch.setattr(je, "upload", Capture(code=503))
    assert je.main([]) == 2                                                        # API 에 사유조차 못 올렸다
    monkeypatch.delenv("ARG_API_TOKEN")
    assert je.main([]) == 2 and "ARG_API_TOKEN" in capsys.readouterr().err


# ---------------------------------------------------------------- dataset served by the ARG API (no external source)
class _Resp:
    def __init__(self, data):
        self._d = data

    def read(self, n=-1):
        return self._d

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_fetch_from_api_uses_only_this_runs_export_with_the_token(tmp_path, digest, monkeypatch):
    seen = []

    class Opener:
        def __init__(self, *handlers):
            self.handlers = handlers

        def open(self, req, timeout):
            seen.append((req.full_url, req.get_header("Authorization"), [type(h).__name__ for h in self.handlers]))
            return _Resp(CASES.read_bytes())
    monkeypatch.setattr(je.urllib.request, "build_opener", lambda *h: Opener(*h))
    api = "http://arg-api.arg-data.svc:8000"
    got = je.fetch_from_api(api, "tkn", "p1", "d1", tmp_path, digest)
    url, auth, handlers = seen[-1]
    assert got.read_bytes() == CASES.read_bytes()
    assert url == f"{api}/v1/projects/p1/datasets/d1/export.jsonl" and auth == "Bearer tkn"
    assert "ProxyHandler" in handlers and "_NoRedirect" in handlers           # no proxy, no redirect following


def test_source_uri_pointing_at_the_api_never_gets_the_token(tmp_path, digest, monkeypatch):
    # confused deputy: a dataset whose source_uri is another project's export must not be read with the Job token
    with pytest.raises(je.JobError, match="허용하지 않는"):
        je.fetch_dataset("http://arg-api.arg-data.svc:8000/v1/projects/other/datasets/x/export.jsonl", tmp_path, digest)
    seen = []
    monkeypatch.setattr(je.urllib.request, "urlopen", lambda req, timeout: seen.append(req.get_header("Authorization")) or _Resp(CASES.read_bytes()))
    je.fetch_dataset("https://arg.example.test/v1/projects/other/datasets/x/export.jsonl", tmp_path, digest)
    assert seen == [None]


def test_job_env_carries_the_dataset_id_not_a_tokened_uri():
    from arg.executor import RunRequest
    from arg.executors import _job_env
    req = RunRequest(run_id="r", project_slug="p1", ref="head", model="m", prompt_id="p", repeats=1, judge=None, dataset_name="ci",
                     dataset_version="1", dataset_digest="d", dataset_source_uri=None, dataset_id="d1")
    env = _job_env(req, "http://arg-api.arg-data.svc:8000", None, {})
    assert env["ARG_DATASET_URI"] == "" and env["ARG_DATASET_ID"] == "d1"


def test_job_runs_the_real_cli_path_end_to_end(monkeypatch, tmp_path, digest):
    """Regression (found running a web-triggered Job on Zadara): the Job built `arg run` options by hand and missed
    options added later (max_cost_usd ...), so every cluster run failed with AttributeError. Only the gateway is faked here."""
    _env(monkeypatch, tmp_path, digest)
    monkeypatch.setenv("ARG_REPEATS", "1")
    monkeypatch.setenv("ARG_PROMPTS_DIR", str(ROOT / "data" / "ci" / "prompts"))
    calls = []

    def fake_llm(model, prompt, temperature, max_tokens, **kw):
        calls.append(model)
        return {"text": "test_failure\nEvidence: FAIL", "prompt_tokens": 5, "completion_tokens": 3, "cost_header": None,
                "finish_reason": "stop", "latency_ms": 1.0, "litellm_call_id": "x", "sent_params": {"max_tokens": max_tokens},
                "applied_tweaks": [], "response_model": "agent-snap"}
    monkeypatch.setattr(ac, "call_llm", fake_llm)
    monkeypatch.setattr(ac, "price_registered", lambda m: False)
    cap = Capture()
    monkeypatch.setattr(je, "upload", cap)
    assert je.main([]) == 0, cap.bodies
    body = cap.bodies[0][4]
    assert body["status"] == "succeeded" and len(calls) == 24
    assert body["result"]["run"]["agent"]["response_models"] == ["agent-snap"]


def test_result_dataset_id_is_the_registered_name_not_the_temp_file(monkeypatch, tmp_path, digest):
    _env(monkeypatch, tmp_path, digest, ARG_DATASET_NAME="ci_failure_cases")
    from arg import cli
    seen = {}

    def fake_main(argv):
        seen["cases"] = argv[argv.index("--cases") + 1]
        out = pathlib.Path(argv[argv.index("--out") + 1])
        out.write_text((FX / "base.json").read_text(encoding="utf-8"), encoding="utf-8")
        return 0
    monkeypatch.setattr(cli, "main", fake_main)
    monkeypatch.setattr(je, "upload", Capture())
    assert je.main([]) == 0 and pathlib.Path(seen["cases"]).name == "ci_failure_cases.jsonl"


# ---------------------------------------------------------------- 프롬프트 저장소 버전(name@vN)을 API 에서 받아 실행
def _registry_opener(seen, body, digest=None):
    class Opener:
        def __init__(self, *handlers):
            self.handlers = handlers

        def open(self, req, timeout):
            seen.append((req.full_url, req.get_header("Authorization"), [type(h).__name__ for h in self.handlers]))
            from arg.versions import prompt_digest
            return _Resp(json.dumps({"name": "greet", "version": 3, "body": body, "digest": digest or prompt_digest(body)}).encode("utf-8"))
    return lambda *h: Opener(*h)


def test_fetch_prompt_version_reads_only_this_projects_version_with_the_token(tmp_path, monkeypatch):
    seen = []
    body = "classify the failure:" + chr(10) + "{{log}}" + chr(10)
    monkeypatch.setattr(je.urllib.request, "build_opener", _registry_opener(seen, body))
    name, digest = je.fetch_prompt_version("http://arg-api.arg-data.svc:8000", "tkn", "p1", "greet@v3", tmp_path / "pr")
    url, auth, handlers = seen[-1]
    assert url == "http://arg-api.arg-data.svc:8000/v1/projects/p1/prompts/greet/versions/3" and auth == "Bearer tkn"
    assert "ProxyHandler" in handlers and "_NoRedirect" in handlers
    assert (tmp_path / "pr" / f"{name}.txt").read_text(encoding="utf-8") == body and len(digest) == 16


def test_fetch_prompt_version_rejects_a_ref_without_version_and_a_body_with_a_different_digest(tmp_path, monkeypatch):
    with pytest.raises(je.JobError, match="name@vN"):
        je.fetch_prompt_version("http://api.invalid", "tkn", "p1", "greet", tmp_path)
    monkeypatch.setattr(je.urllib.request, "build_opener", _registry_opener([], "body", digest="0000000000000000"))
    with pytest.raises(je.JobError, match="지문이 API 가 알려 준 값과 다르다"):
        je.fetch_prompt_version("http://api.invalid", "tkn", "p1", "greet@v1", tmp_path)


def test_job_with_registry_source_runs_the_fetched_prompt_and_records_version_and_source(monkeypatch, tmp_path, digest):
    _env(monkeypatch, tmp_path, digest, ARG_PROMPT_ID="greet@v3", ARG_PROMPT_SOURCE="registry")
    monkeypatch.setenv("ARG_REPEATS", "1")
    seen = []
    text = (ROOT / "data" / "ci" / "prompts" / "ci_full.txt").read_text(encoding="utf-8")
    monkeypatch.setattr(je.urllib.request, "build_opener", _registry_opener(seen, text))
    prompts_used = []

    def fake_llm(model, prompt, temperature, max_tokens, **kw):
        prompts_used.append(prompt)
        return {"text": "test_failure" + chr(10) + "Evidence: FAIL", "prompt_tokens": 5, "completion_tokens": 3, "cost_header": None,
                "finish_reason": "stop", "latency_ms": 1.0, "litellm_call_id": "x", "sent_params": {"max_tokens": max_tokens},
                "applied_tweaks": [], "response_model": "agent-snap", "gateway_model_name": "openai/agent", "gateway_model_id": "gid", "gateway_version": "1.104.0"}
    monkeypatch.setattr(ac, "call_llm", fake_llm)
    monkeypatch.setattr(ac, "price_registered", lambda m: False)
    cap = Capture()
    monkeypatch.setattr(je, "upload", cap)
    assert je.main([]) == 0, cap.bodies
    ag = cap.bodies[0][4]["result"]["run"]["agent"]
    assert (ag["prompt_id"], ag["prompt_name"], ag["prompt_version"], ag["prompt_source"]) == ("greet@v3", "greet", 3, "registry")
    assert ag["gateway_model_names"] == ["openai/agent"] and ag["response_model_counts"] == {"agent-snap": 24} and ag["version_status"] == "snapshot"
    assert seen and seen[0][0].endswith("/v1/projects/p1/prompts/greet/versions/3") and prompts_used


def test_job_env_carries_the_prompt_source_only_for_registry_prompts():
    from arg.executor import RunRequest
    from arg.executors import _job_env
    mk = lambda **kw: RunRequest(run_id="r", project_slug="p1", ref="head", model="m", prompt_id="greet@v1", repeats=1, judge=None, dataset_name="ci",
                                 dataset_version="1", dataset_digest="d", dataset_source_uri=None, dataset_id="d1", **kw)
    assert _job_env(mk(prompt_source="registry"), "http://a", None, {})["ARG_PROMPT_SOURCE"] == "registry"
    assert "ARG_PROMPT_SOURCE" not in _job_env(mk(), "http://a", None, {})


class _FakeOpen:
    """Fails with the given errors in order, then returns 'ok'."""

    def __init__(self, errors):
        self.errors, self.calls = list(errors), 0

    def __call__(self, req, timeout):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return "ok"


def test_open_retries_connection_refused_until_api_reachable():
    # A freshly started Job pod can be refused for a few seconds before network policy applies (#167).
    import urllib.error
    slept = []
    fake = _FakeOpen([urllib.error.URLError(ConnectionRefusedError(111, "refused"))] * 2)
    assert je._open(fake, object(), timeout=5, sleep=slept.append) == "ok"
    assert fake.calls == 3 and slept == [1, 2]


@pytest.mark.parametrize("err", [
    "http_500",
    "timeout",
])
def test_open_does_not_retry_after_request_reached_server(err):
    # HTTP errors and timeouts may mean the server already processed the POST; retrying could double-submit.
    import io
    import urllib.error
    e = (urllib.error.HTTPError("http://x", 500, "boom", {}, io.BytesIO(b"")) if err == "http_500"
         else urllib.error.URLError(TimeoutError("timed out")))
    fake, slept = _FakeOpen([e]), []
    with pytest.raises(urllib.error.URLError):
        je._open(fake, object(), timeout=5, sleep=slept.append)
    assert fake.calls == 1 and slept == []


def test_open_gives_up_after_all_retries():
    import urllib.error
    slept = []
    fake = _FakeOpen([urllib.error.URLError(ConnectionRefusedError(111, "refused"))] * 10)
    with pytest.raises(urllib.error.URLError):
        je._open(fake, object(), timeout=5, sleep=slept.append)
    assert fake.calls == len(je.CONNECT_RETRY_DELAYS_S) + 1 and slept == list(je.CONNECT_RETRY_DELAYS_S)


def test_open_retries_unresolved_dns_name():
    import socket
    import urllib.error
    slept = []
    fake = _FakeOpen([urllib.error.URLError(socket.gaierror(-2, "Name or service not known"))])
    assert je._open(fake, object(), timeout=5, sleep=slept.append) == "ok"
    assert fake.calls == 2 and slept == [1]


def test_upload_retries_a_refused_connection_and_posts_once(monkeypatch):
    import urllib.error

    class Resp:
        status = 201

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    fake = _FakeOpen([urllib.error.URLError(ConnectionRefusedError(111, "refused"))])
    monkeypatch.setattr(je.urllib.request, "urlopen", lambda req, timeout: (fake(req, timeout), Resp())[1])
    monkeypatch.setattr(je.time, "sleep", lambda s: None)
    assert je.upload("http://api", "tok", "p1", "r1", {"status": "failed"}) == 201
    assert fake.calls == 2
