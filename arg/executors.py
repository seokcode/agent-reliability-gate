"""평가 실행기 구현.

- LocalExecutor : 개발용. `python -m arg.job_entry` 를 하위 프로세스로 띄운다(비동기). DB 연결 정보는 자식 프로세스 환경에서 제거한다.
- KubernetesExecutor : 클러스터가 있는 환경의 선택 경로. batch/v1 Job 을 arg-eval 네임스페이스에 만든다.
  고정 이미지, 비루트, 읽기 전용 루트 파일시스템, 모든 capability 제거, 자원 제한, backoffLimit 0, 종료 후 TTL, activeDeadlineSeconds,
  Kubernetes API 토큰 자동 마운트 없음(Job 은 클러스터 API 가 필요 없다). DB 환경변수 없음. 비밀값은 Secret 참조(valueFrom)로만 전달한다.
  쿠버네티스 클라이언트 라이브러리 없이 in-cluster REST 로 호출하며, HTTP 호출은 주입 가능해서 클러스터 없이 단위 시험한다.
이 PC 에는 클러스터가 없어 KubernetesExecutor 의 실제 클러스터 실행은 **미검증**이다(매니페스트·호출 형태만 시험).
"""
from __future__ import annotations

import json
import os
import re
import ssl
import subprocess
import sys
import urllib.request
from typing import Callable

from .executor import Executor, RunRequest

SA_DIR = "/var/run/secrets/kubernetes.io/serviceaccount"
# 자식 프로세스(Job)에 넘기지 않는 환경변수: DB 와 API 서버 쪽 비밀. Job 은 DB 에 직접 연결하지 않는다.
STRIPPED_ENV = ("ARG_DATABASE_URL", "ARG_API_TOKENS_FILE", "ARG_DEV_TOKEN", "ARG_ALLOW_DEV_TOKEN")


def _job_env(req: RunRequest, api_url: str, api_token: str | None, extra: dict[str, str]) -> dict[str, str]:
    env = {
        "ARG_RUN_ID": req.run_id, "ARG_PROJECT": req.project_slug, "ARG_API_URL": api_url, "ARG_REF": req.ref,
        "ARG_MODEL": req.model, "ARG_PROMPT_ID": req.prompt_id, "ARG_REPEATS": str(req.repeats), "ARG_JUDGE": req.judge or "none",
        "ARG_DATASET_URI": req.dataset_source_uri or "", "ARG_DATASET_DIGEST": req.dataset_digest,
        "PYTHONUTF8": "1", "DEEPEVAL_TELEMETRY_OPT_OUT": "YES",
    }
    if api_token:
        env["ARG_API_TOKEN"] = api_token
    env.update(extra)
    return env


class LocalExecutor:
    name = "local"

    def __init__(self, api_url: str | None = None, api_token: str | None = None, cmd: list[str] | None = None, workdir: str | None = None):
        self.api_url = api_url or os.environ.get("ARG_API_INTERNAL_URL", "http://127.0.0.1:8000")
        self.api_token = api_token or os.environ.get("ARG_JOB_API_TOKEN")
        self.cmd = cmd or [sys.executable, "-m", "arg.job_entry"]
        self.workdir = workdir
        self._procs: dict[str, subprocess.Popen] = {}

    def submit(self, req: RunRequest) -> str:
        env = {k: v for k, v in os.environ.items() if k not in STRIPPED_ENV}
        env.update(_job_env(req, self.api_url, self.api_token, {}))
        job = f"local-{req.run_id[:8]}"
        self._procs[job] = subprocess.Popen(self.cmd, env=env, cwd=self.workdir, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return job

    def cancel(self, job_name: str) -> bool:
        p = self._procs.get(job_name)
        if p is None or p.poll() is not None:
            return False
        p.terminate()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
        return True

    def status(self, job_name: str) -> str:
        p = self._procs.get(job_name)
        if p is None:
            return "unknown"
        rc = p.poll()
        return "running" if rc is None else ("succeeded" if rc == 0 else "failed")


def _dns_label(s: str, limit: int = 63) -> str:
    return re.sub(r"[^a-z0-9-]", "-", s.lower()).strip("-")[:limit].strip("-")


def build_job_manifest(req: RunRequest, *, image: str, namespace: str = "arg-eval", api_url: str,
                       token_secret: tuple[str, str] = ("arg-eval-job-token", "token"),
                       model_secret: tuple[str, str] | None = ("arg-eval-model-key", "key"),
                       service_account: str | None = None, timeout_seconds: int = 3600,
                       cpu_limit: str = "1", memory_limit: str = "1Gi", gateway_url: str | None = None,
                       data_dir: str = "/opt/arg-data") -> dict:
    """일회성 평가 Job 매니페스트(순수 함수). 비밀값은 Secret 참조로만 들어가며 매니페스트에 값이 없다.
    data_dir: 평가 입력(labels.json·prompts/)이 있는 경로. eval 이미지가 /opt/arg-data 에 포함한다(#77). 예전 기본값 /work/data 는 빈 emptyDir 이라 모든 평가가 실패했다."""
    name = _dns_label(f"arg-eval-{req.run_id[:8]}-{req.run_id[-4:]}")
    env = [{"name": k, "value": v} for k, v in _job_env(req, api_url, None, {"ARG_OUT_DIR": "/work/out", "ARG_DATA_DIR": data_dir}).items()]
    env.append({"name": "ARG_API_TOKEN", "valueFrom": {"secretKeyRef": {"name": token_secret[0], "key": token_secret[1]}}})
    if gateway_url:
        # 모델 게이트웨이 주소(비밀 아님). 이것이 없으면 Job 은 arg.common 의 로컬 기본값(127.0.0.1:4000)으로 호출해 클러스터에서는 연결되지 않는다(#23).
        env.append({"name": "LITELLM_BASE_URL", "value": gateway_url})
    if model_secret:
        # 모델 게이트웨이(LiteLLM) 호출 키. optional=True 라 Secret 이 없어도 Job 은 뜨고 모델 호출 시점에 401 로 실패한다.
        # 운영자는 eval 네임스페이스에 이 Secret(기본 이름 arg-eval-model-key)을 만들어야 한다(NOTES.txt·deploy/helm/README.md 체크리스트).
        # KNOWN LIMITATION(#10): optional→False(없으면 Job 즉시 실패)로 바꾸는 fail-fast 와 submit() 에서 이름 설정화는
        # 런타임 동작 변경이라 클러스터 E2E 가 필요해 #4/#8 후속으로 이연한다.
        env.append({"name": "LITELLM_API_KEY", "valueFrom": {"secretKeyRef": {"name": model_secret[0], "key": model_secret[1], "optional": True}}})
    pod_spec = {
        "restartPolicy": "Never",
        "automountServiceAccountToken": False,         # Job 은 클러스터 API 를 쓰지 않는다
        "securityContext": {"runAsNonRoot": True, "runAsUser": 10001, "runAsGroup": 10001, "fsGroup": 10001,
                            "seccompProfile": {"type": "RuntimeDefault"}},
        "containers": [{
            "name": "eval", "image": image, "imagePullPolicy": "IfNotPresent",
            "command": ["python", "-m", "arg.job_entry"], "env": env,
            "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "capabilities": {"drop": ["ALL"]}},
            "resources": {"requests": {"cpu": "250m", "memory": "512Mi"}, "limits": {"cpu": cpu_limit, "memory": memory_limit}},
            "volumeMounts": [{"name": "work", "mountPath": "/work"}, {"name": "tmp", "mountPath": "/tmp"}],
        }],
        "volumes": [{"name": "work", "emptyDir": {"sizeLimit": "512Mi"}}, {"name": "tmp", "emptyDir": {"sizeLimit": "128Mi"}}],
    }
    if service_account:
        pod_spec["serviceAccountName"] = service_account
    return {
        "apiVersion": "batch/v1", "kind": "Job",
        "metadata": {"name": name, "namespace": namespace,
                     "labels": {"app.kubernetes.io/name": "arg-eval", "app.kubernetes.io/part-of": "arg", "arg.run-id": req.run_id}},
        "spec": {"backoffLimit": 0, "ttlSecondsAfterFinished": 3600, "activeDeadlineSeconds": timeout_seconds,
                 "template": {"metadata": {"labels": {"app.kubernetes.io/name": "arg-eval", "arg.run-id": req.run_id}}, "spec": pod_spec}},
    }


HttpFn = Callable[[str, str, dict | None], tuple[int, dict]]


def _in_cluster_http(method: str, url: str, body: dict | None) -> tuple[int, dict]:
    token = open(f"{SA_DIR}/token", encoding="utf-8").read().strip()
    ctx = ssl.create_default_context(cafile=f"{SA_DIR}/ca.crt")
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20, context=ctx) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {"message": e.reason}


class KubernetesExecutor:
    name = "k8s"

    def __init__(self, image: str | None = None, namespace: str | None = None, api_url: str | None = None, http: HttpFn | None = None,
                 base: str = "https://kubernetes.default.svc", timeout_seconds: int | None = None, service_account: str | None = None):
        self.image = image or os.environ.get("ARG_EVAL_IMAGE", "")
        if not self.image:
            raise RuntimeError("ARG_EVAL_IMAGE 가 필요하다(평가 Job 이미지, 태그 대신 digest 고정을 권장)")
        self.namespace = namespace or os.environ.get("ARG_K8S_NAMESPACE", "arg-eval")
        self.api_url = api_url or os.environ.get("ARG_API_INTERNAL_URL", "http://arg-api.arg-app.svc:8000")
        self.timeout_seconds = timeout_seconds or int(os.environ.get("ARG_RUN_TIMEOUT_SECONDS", "3600"))
        self.service_account = service_account or os.environ.get("ARG_EVAL_SERVICE_ACCOUNT") or None
        self._http = http or _in_cluster_http
        self._base = base

    def _jobs(self) -> str:
        return f"{self._base}/apis/batch/v1/namespaces/{self.namespace}/jobs"

    def submit(self, req: RunRequest) -> str:
        manifest = build_job_manifest(req, image=self.image, namespace=self.namespace, api_url=self.api_url,
                                      service_account=self.service_account, timeout_seconds=self.timeout_seconds,
                                      gateway_url=os.environ.get("LITELLM_BASE_URL") or None)
        code, body = self._http("POST", self._jobs(), manifest)
        if code not in (200, 201):
            raise RuntimeError(f"Job 생성 실패: HTTP {code} {str(body.get('message', ''))[:200]}")
        return manifest["metadata"]["name"]

    def cancel(self, job_name: str) -> bool:
        code, _ = self._http("DELETE", f"{self._jobs()}/{job_name}?propagationPolicy=Background", {"propagationPolicy": "Background"})
        return code in (200, 202, 404)

    def status(self, job_name: str) -> str:
        code, body = self._http("GET", f"{self._jobs()}/{job_name}", None)
        if code == 404:
            return "unknown"
        st = (body or {}).get("status", {})
        if st.get("succeeded"):
            return "succeeded"
        if st.get("failed"):
            return "failed"
        return "running"


def build(name: str) -> Executor:
    if name == "local":
        return LocalExecutor()
    if name == "k8s":
        return KubernetesExecutor()
    raise ValueError(f"알 수 없는 실행기: {name!r} (noop|local|k8s)")
