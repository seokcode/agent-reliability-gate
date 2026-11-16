"""#262: the cross-judge model reaches cluster evaluation Jobs (chart value -> API env -> Job env -> arg run)."""
import pathlib
import shutil
import subprocess

import pytest
import yaml

from arg import executors, job_entry as je
from arg.executor import RunRequest

ROOT = pathlib.Path(__file__).resolve().parents[1]
REQ = RunRequest(run_id="11111111-2222-3333-4444-555555555555", project_slug="p1", ref="head", model="m", prompt_id="ci_full",
                 repeats=1, judge="solar-pro4", dataset_name="ci", dataset_version="1", dataset_digest="d" * 16,
                 dataset_source_uri="https://example.invalid/cases.jsonl")
HELM = shutil.which("helm")


def _env(m):
    return {e["name"]: e.get("value") for e in m["spec"]["template"]["spec"]["containers"][0]["env"]}


def _manifest(**kw):
    return executors.build_job_manifest(REQ, image="registry.invalid/arg-eval@sha256:" + "a" * 64,
                                        api_url="http://arg-api.arg-app.svc:8000", **kw)


def test_job_env_carries_cross_judge_when_configured():
    assert _env(_manifest(cross_judge="solar-mini4"))["ARG_CROSS_JUDGE"] == "solar-mini4"


def test_job_env_omits_cross_judge_by_default():
    assert "ARG_CROSS_JUDGE" not in _env(_manifest())


def test_executor_reads_cross_judge_from_api_environment(monkeypatch):
    monkeypatch.setenv("ARG_EVAL_CROSS_JUDGE", "solar-mini4")
    seen = {}
    ex = executors.KubernetesExecutor.__new__(executors.KubernetesExecutor)
    ex.image, ex.namespace, ex.api_url, ex.service_account, ex.timeout_seconds, ex.model_secret = \
        "img", "arg-eval", "http://api", None, 60, None
    ex._base = "https://kube.invalid"
    ex._http = lambda method, url, body: (seen.setdefault("m", body), (201, {}))[1]
    ex.submit(REQ)
    assert _env(seen["m"])["ARG_CROSS_JUDGE"] == "solar-mini4"


@pytest.mark.parametrize("judge,cross,expected", [
    ("solar-pro4", "solar-mini4", ["--cross-judge", "solar-mini4"]),
    ("solar-pro4", "", None),                              # not configured: arg run default
    ("none", "solar-mini4", ["--cross-judge", "none"]),    # no main judge -> no cross judge
])
def test_job_entry_passes_cross_judge_to_arg_run(monkeypatch, tmp_path, judge, cross, expected):
    from arg import cli, common as ac
    from tests.test_job_entry import CASES, _env as job_env
    job_env(monkeypatch, tmp_path, ac.cases_digest(CASES), ARG_JUDGE=judge, ARG_CROSS_JUDGE=cross)
    seen = {}

    def fake_main(argv):
        seen["argv"] = argv
        return 1                                           # stop right after argv is built
    monkeypatch.setattr(cli, "main", fake_main)
    monkeypatch.setattr(je, "upload", lambda *a, **k: 200)
    je.main([])
    argv = seen["argv"]
    if expected is None:
        assert "--cross-judge" not in argv
    else:
        i = argv.index("--cross-judge")
        assert argv[i:i + 2] == expected


@pytest.mark.skipif(HELM is None, reason="helm 이 없어 차트 렌더링을 건너뜀")
def test_zadara_values_set_same_provider_cross_judge_on_the_api():
    out = subprocess.run([HELM, "template", "arg", str(ROOT / "deploy" / "helm" / "arg"), "-n", "arg-data",
                          "-f", str(ROOT / "deploy" / "providers" / "zadara" / "values.yaml"),
                          "--set", "networkPolicy.kubeApiCidr=10.9.9.9/32", "--set", "networkPolicy.externalDb.cidr=10.8.8.8/32"],
                         capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    api = next(d for d in yaml.safe_load_all(out.stdout) if d and d["kind"] == "Deployment" and d["metadata"]["name"] == "arg-api")
    env = {e["name"]: e.get("value") for e in api["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert env["ARG_EVAL_CROSS_JUDGE"] == "solar-mini4"
