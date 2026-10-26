"""평가 실행기 시험. KubernetesExecutor 는 이 PC 에 클러스터가 없어 **매니페스트와 호출 형태만** 검증한다(실제 클러스터 실행은 미검증)."""
import json
import sys
import time

import pytest

from arg import executors
from arg.executor import NoopExecutor, RunRequest

REQ = RunRequest(run_id="0b6f2f0e-1c1d-4a52-9d6f-3a6f0c1e9b77", project_slug="p1", ref="head", model="solar-mini4", prompt_id="ci_full8_other",
                 repeats=3, judge=None, dataset_name="ci", dataset_version="1", dataset_digest="34eb73a8222d0f9f",
                 dataset_source_uri="https://example.invalid/cases.jsonl")


def manifest(**kw):
    return executors.build_job_manifest(REQ, image="registry.invalid/arg-eval@sha256:" + "a" * 64, api_url="http://arg-api.arg-app.svc:8000", **kw)


def test_job_manifest_is_locked_down():
    m = manifest()
    spec, pod = m["spec"], m["spec"]["template"]["spec"]
    c = pod["containers"][0]
    assert m["kind"] == "Job" and m["metadata"]["namespace"] == "arg-eval"
    assert spec["backoffLimit"] == 0 and spec["ttlSecondsAfterFinished"] > 0 and spec["activeDeadlineSeconds"] == 3600
    assert pod["restartPolicy"] == "Never" and pod["automountServiceAccountToken"] is False       # Job 은 클러스터 API 가 필요 없다
    assert pod["securityContext"]["runAsNonRoot"] is True and pod["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
    assert c["securityContext"] == {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "capabilities": {"drop": ["ALL"]}}
    assert set(c["resources"]["limits"]) == {"cpu", "memory"} and set(c["resources"]["requests"]) == {"cpu", "memory"}
    assert "@sha256:" in c["image"]
    assert len(m["metadata"]["name"]) <= 63 and m["metadata"]["name"].startswith("arg-eval-")


def test_job_has_no_database_access_and_no_secret_values():
    m = manifest()
    env = m["spec"]["template"]["spec"]["containers"][0]["env"]
    names = {e["name"] for e in env}
    assert "ARG_DATABASE_URL" not in names and "ARG_API_TOKENS_FILE" not in names                # Job 은 DB 에 직접 연결하지 않는다
    token = next(e for e in env if e["name"] == "ARG_API_TOKEN")
    assert "value" not in token and token["valueFrom"]["secretKeyRef"]["name"] == "arg-eval-job-token"   # 비밀은 Secret 참조뿐
    blob = json.dumps(m)
    for forbidden in ("sk-", "Bearer ", "password", "postgresql://"):
        assert forbidden not in blob
    assert next(e for e in env if e["name"] == "ARG_DATASET_DIGEST")["value"] == REQ.dataset_digest


def test_job_injects_model_key_as_secret_ref_with_documented_name():
    # 평가 Job 이 모델 게이트웨이(LiteLLM) 를 호출할 키. 운영자 체크리스트(NOTES.txt/README)의
    # Secret 이름과 반드시 일치해야 한다. 값이 아니라 Secret 참조로만 들어간다(#10).
    env = manifest()["spec"]["template"]["spec"]["containers"][0]["env"]
    key = next(e for e in env if e["name"] == "LITELLM_API_KEY")
    assert "value" not in key
    ref = key["valueFrom"]["secretKeyRef"]
    assert ref["name"] == "arg-eval-model-key" and ref["key"] == "key"
    # KNOWN LIMITATION(#10): optional=True 라 Secret 이 없어도 Job 은 뜨고 모델 호출 시 401.
    # fail-fast(optional=False) 전환은 클러스터 E2E 가 필요해 #4/#8 후속으로 이연한다.
    assert ref["optional"] is True


def test_job_omits_model_key_when_model_secret_disabled():
    env = manifest(model_secret=None)["spec"]["template"]["spec"]["containers"][0]["env"]
    assert not any(e["name"] == "LITELLM_API_KEY" for e in env)


def test_kubernetes_executor_uses_default_model_secret_name():
    # submit() 은 현재 model_secret 을 전달하지 않아 기본 이름이 쓰인다(#10 문서화 대상).
    # 이 기본 이름이 바뀌면 운영자 문서도 함께 바뀌어야 하므로 고정한다.
    http = FakeK8s({"POST": (201, {})})
    ex = executors.KubernetesExecutor(image="img@sha256:" + "b" * 64, http=http)
    ex.submit(REQ)
    _, _, body = http.calls[0]
    env = body["spec"]["template"]["spec"]["containers"][0]["env"]
    ref = next(e for e in env if e["name"] == "LITELLM_API_KEY")["valueFrom"]["secretKeyRef"]
    assert ref["name"] == "arg-eval-model-key"


def test_job_manifest_custom_namespace_service_account_and_timeout():
    m = manifest(namespace="eval-x", service_account="arg-eval-sa", timeout_seconds=120)
    assert m["metadata"]["namespace"] == "eval-x" and m["spec"]["activeDeadlineSeconds"] == 120
    assert m["spec"]["template"]["spec"]["serviceAccountName"] == "arg-eval-sa"


class FakeK8s:
    def __init__(self, replies=None):
        self.calls, self.replies = [], replies or {}

    def __call__(self, method, url, body):
        self.calls.append((method, url, body))
        return self.replies.get(method, (201, {}))


def test_kubernetes_executor_calls_api_in_expected_shape():
    http = FakeK8s({"POST": (201, {}), "DELETE": (200, {}), "GET": (200, {"status": {"succeeded": 1}})})
    ex = executors.KubernetesExecutor(image="img@sha256:" + "b" * 64, http=http)
    job = ex.submit(REQ)
    method, url, body = http.calls[0]
    assert method == "POST" and url.endswith("/apis/batch/v1/namespaces/arg-eval/jobs") and body["metadata"]["name"] == job
    assert ex.status(job) == "succeeded"
    assert ex.cancel(job) is True and http.calls[-1][0] == "DELETE" and "propagationPolicy=Background" in http.calls[-1][1]
    http.replies["GET"] = (200, {"status": {"failed": 1}})
    assert ex.status(job) == "failed"
    http.replies["GET"] = (200, {"status": {"active": 1}})
    assert ex.status(job) == "running"
    http.replies["GET"] = (404, {})
    assert ex.status(job) == "unknown"


def test_kubernetes_executor_reports_creation_failure_and_needs_image(monkeypatch):
    ex = executors.KubernetesExecutor(image="img", http=FakeK8s({"POST": (403, {"message": "forbidden"})}))
    with pytest.raises(RuntimeError, match="403"):
        ex.submit(REQ)
    monkeypatch.delenv("ARG_EVAL_IMAGE", raising=False)
    with pytest.raises(RuntimeError, match="ARG_EVAL_IMAGE"):
        executors.KubernetesExecutor(image="")


def _wait(ex, job, want, secs=15):
    end = time.time() + secs
    while time.time() < end:
        if ex.status(job) == want:
            return True
        time.sleep(0.1)
    return False


def test_local_executor_runs_job_process_without_db_url(tmp_path, monkeypatch):
    """자식 프로세스는 ARG_DATABASE_URL 을 받지 않고, 실행 정보를 환경변수로 받는다."""
    monkeypatch.setenv("ARG_DATABASE_URL", "postgresql://should-not-leak")
    out = tmp_path / "env.json"
    script = tmp_path / "job.py"
    script.write_text("import json,os,sys\njson.dump({k:v for k,v in os.environ.items() if k.startswith('ARG_')}, open(sys.argv[1],'w'))\n", encoding="utf-8")
    ex = executors.LocalExecutor(api_url="http://api.invalid", api_token="tok-123456", cmd=[sys.executable, str(script), str(out)])
    job = ex.submit(REQ)
    assert _wait(ex, job, "succeeded")
    env = json.loads(out.read_text(encoding="utf-8"))
    assert "ARG_DATABASE_URL" not in env and env["ARG_RUN_ID"] == REQ.run_id and env["ARG_DATASET_DIGEST"] == REQ.dataset_digest
    assert env["ARG_API_URL"] == "http://api.invalid" and env["ARG_JUDGE"] == "none" and env["ARG_PROJECT"] == "p1"


def test_local_executor_failure_cancel_and_unknown(tmp_path):
    bad = executors.LocalExecutor(cmd=[sys.executable, "-c", "import sys; sys.exit(3)"])
    job = bad.submit(REQ)
    assert _wait(bad, job, "failed")
    slow = executors.LocalExecutor(cmd=[sys.executable, "-c", "import time; time.sleep(60)"])
    j2 = slow.submit(REQ)
    assert slow.status(j2) == "running" and slow.cancel(j2) is True
    assert _wait(slow, j2, "failed")                       # 종료된 프로세스는 더 이상 running 이 아니다
    assert slow.cancel(j2) is False and slow.status("nope") == "unknown"


def test_build_and_noop():
    assert isinstance(executors.build("local"), executors.LocalExecutor)
    with pytest.raises(ValueError):
        executors.build("docker-swarm")
    n = NoopExecutor()
    assert n.status(n.submit(REQ)) == "unknown"


def test_job_gets_the_gateway_url_from_the_api_environment_and_never_a_secret_value(monkeypatch):
    """#23: API 에만 있던 LITELLM_BASE_URL 이 Job 에 전달되지 않으면 Job 은 로컬 기본값(127.0.0.1:4000)으로 호출해 클러스터에서 연결되지 않는다."""
    assert "LITELLM_BASE_URL" not in {e["name"] for e in manifest()["spec"]["template"]["spec"]["containers"][0]["env"]}       # 주소가 없으면 넣지 않는다
    env = {e["name"]: e for e in manifest(gateway_url="http://litellm.gateway.svc:4000")["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert env["LITELLM_BASE_URL"] == {"name": "LITELLM_BASE_URL", "value": "http://litellm.gateway.svc:4000"}
    assert "valueFrom" in env["LITELLM_API_KEY"] and "value" not in env["LITELLM_API_KEY"]                                  # 키는 여전히 Secret 참조
    # KubernetesExecutor.submit 은 자신의 환경변수에서 주소를 읽어 매니페스트에 싣는다
    monkeypatch.setenv("LITELLM_BASE_URL", "http://gw.example.test:4000")
    http = FakeK8s({"POST": (201, {})})
    executors.KubernetesExecutor(image="img@sha256:" + "b" * 64, http=http).submit(REQ)
    sent = http.calls[0][2]["spec"]["template"]["spec"]["containers"][0]["env"]
    assert {"name": "LITELLM_BASE_URL", "value": "http://gw.example.test:4000"} in sent
    monkeypatch.delenv("LITELLM_BASE_URL")
    http2 = FakeK8s({"POST": (201, {})})
    executors.KubernetesExecutor(image="img@sha256:" + "b" * 64, http=http2).submit(REQ)
    assert "LITELLM_BASE_URL" not in {e["name"] for e in http2.calls[0][2]["spec"]["template"]["spec"]["containers"][0]["env"]}


def test_job_reads_evaluation_inputs_from_the_image_not_from_an_empty_volume():
    """#77: ARG_DATA_DIR 이 빈 emptyDir(/work/data)이면 labels.json·프롬프트를 찾지 못해 모든 클러스터 평가가 실패했다. 이미지의 /opt/arg-data 를 가리켜야 한다."""
    c = manifest()["spec"]["template"]["spec"]["containers"][0]
    env = {e["name"]: e.get("value") for e in c["env"]}
    assert env["ARG_DATA_DIR"] == "/opt/arg-data"
    mounts = {m["mountPath"] for m in c["volumeMounts"]}
    assert "/opt/arg-data" not in mounts and not env["ARG_DATA_DIR"].startswith(tuple(mounts))      # 쓰기 가능한 볼륨이 입력 경로를 가리지 않는다
    assert env["ARG_OUT_DIR"].startswith("/work/")                                                   # 출력만 쓰기 가능한 /work 로
    custom = {e["name"]: e.get("value") for e in manifest(data_dir="/custom")["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert custom["ARG_DATA_DIR"] == "/custom"
