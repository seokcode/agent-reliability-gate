"""#167: per-model agent output cap reaches cluster evaluation Jobs (chart value -> API env -> Job env -> arg run)."""
import json
import pathlib
import shutil
import subprocess

import pytest
import yaml

from arg import executors
from arg.executor import RunRequest

ROOT = pathlib.Path(__file__).resolve().parents[1]
HELM = shutil.which("helm")


def _req(model):
    return RunRequest(run_id="11111111-2222-3333-4444-555555555555", project_slug="p1", ref="head", model=model,
                      prompt_id="ci_full", repeats=1, judge="solar-pro4", dataset_name="ci", dataset_version="1",
                      dataset_digest="d" * 16, dataset_source_uri="https://example.invalid/cases.jsonl")


def _submitted_env(monkeypatch, model, raw):
    monkeypatch.setenv("ARG_EVAL_MAX_TOKENS", raw)
    seen = {}
    ex = executors.KubernetesExecutor.__new__(executors.KubernetesExecutor)
    ex.image, ex.namespace, ex.api_url, ex.service_account, ex.timeout_seconds, ex.model_secret = \
        "img", "arg-eval", "http://api", None, 60, None
    ex._base = "https://kube.invalid"
    ex._http = lambda method, url, body: (seen.setdefault("m", body), (201, {}))[1]
    ex.submit(_req(model))
    return {e["name"]: e.get("value") for e in seen["m"]["spec"]["template"]["spec"]["containers"][0]["env"]}


def test_configured_model_gets_its_output_cap(monkeypatch):
    assert _submitted_env(monkeypatch, "syn-pro", '{"syn-pro": 1024}')["ARG_MAX_TOKENS"] == "1024"


@pytest.mark.parametrize("model,raw", [("solar-pro4", '{"syn-pro": 1024}'), ("syn-pro", "")])
def test_other_models_keep_job_default(monkeypatch, model, raw):
    # Changing the cap for every model would change generation params and disturb comparisons with earlier runs.
    assert "ARG_MAX_TOKENS" not in _submitted_env(monkeypatch, model, raw)


@pytest.mark.parametrize("raw", ["[1024]", "not json", '{"syn-pro": 0}', '{"syn-pro": "1024"}', '{"syn-pro": true}',
                                 json.dumps({"syn-pro": executors.MAX_TOKENS_LIMIT + 1})])
def test_invalid_table_is_rejected(raw):
    with pytest.raises(ValueError, match="ARG_EVAL_MAX_TOKENS"):
        executors.max_tokens_for("syn-pro", raw)


@pytest.mark.skipif(HELM is None, reason="helm 이 없어 차트 렌더링을 건너뜀")
def test_zadara_values_render_syn_pro_cap_on_the_api():
    out = subprocess.run([HELM, "template", "arg", str(ROOT / "deploy" / "helm" / "arg"), "-n", "arg-data",
                          "-f", str(ROOT / "deploy" / "providers" / "zadara" / "values.yaml"),
                          "--set", "networkPolicy.kubeApiCidr=10.9.9.9/32", "--set", "networkPolicy.externalDb.cidr=10.8.8.8/32"],
                         capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    api = next(d for d in yaml.safe_load_all(out.stdout) if d and d["kind"] == "Deployment" and d["metadata"]["name"] == "arg-api")
    env = {e["name"]: e.get("value") for e in api["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert json.loads(env["ARG_EVAL_MAX_TOKENS"]) == {"syn-pro": 1024}
    assert executors.max_tokens_for("syn-pro", env["ARG_EVAL_MAX_TOKENS"]) == 1024
