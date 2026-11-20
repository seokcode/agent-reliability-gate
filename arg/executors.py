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

from . import common as _c
from .executor import Executor, RunRequest

SA_DIR = "/var/run/secrets/kubernetes.io/serviceaccount"
# 자식 프로세스(Job)에 넘기지 않는 환경변수: DB 와 API 서버 쪽 비밀. Job 은 DB 에 직접 연결하지 않는다.
STRIPPED_ENV = ("ARG_DATABASE_URL", "ARG_API_TOKENS_FILE", "ARG_DEV_TOKEN", "ARG_ALLOW_DEV_TOKEN")


def _job_env(req: RunRequest, api_url: str, api_token: str | None, extra: dict[str, str]) -> dict[str, str]:
    env = {
        "ARG_RUN_ID": req.run_id, "ARG_PROJECT": req.project_slug, "ARG_API_URL": api_url, "ARG_REF": req.ref,
        "ARG_MODEL": req.model, "ARG_PROMPT_ID": req.prompt_id, "ARG_REPEATS": str(req.repeats), "ARG_JUDGE": req.judge or "none",
        # source_uri 가 없으면 Job 이 ARG_DATASET_ID 로 export 주소를 직접 만들고 그 주소에만 토큰을 붙인다(source_uri 에는 토큰을 붙이지 않는다)
        "ARG_DATASET_URI": req.dataset_source_uri or "", "ARG_DATASET_ID": req.dataset_id or "", "ARG_DATASET_NAME": req.dataset_name or "",
        "ARG_DATASET_DIGEST": req.dataset_digest,
        "PYTHONUTF8": "1", "DEEPEVAL_TELEMETRY_OPT_OUT": "YES",
    }
    if req.prompt_source:
        env["ARG_PROMPT_SOURCE"] = req.prompt_source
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


MAX_TOKENS_LIMIT = 32768


def max_tokens_for(model: str, raw: str) -> int | None:
    """차트 값 evalJob.maxTokens(모델 이름 → 출력 상한, JSON)에서 이 모델의 값을 찾는다(#167).
    모델별로만 둔다: 전체 상한을 바꾸면 기존 실행과 생성 매개변수가 달라져 비교가 흔들린다. 형식이 틀리면 Job 생성을 막는다."""
    if not raw.strip():
        return None
    try:
        table = json.loads(raw)
    except ValueError:
        raise ValueError("ARG_EVAL_MAX_TOKENS 는 JSON 객체여야 한다(예: {\"syn-pro\": 1024})") from None
    if not isinstance(table, dict):
        raise ValueError("ARG_EVAL_MAX_TOKENS 는 JSON 객체여야 한다(예: {\"syn-pro\": 1024})")
    v = table.get(model)
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= MAX_TOKENS_LIMIT:
        raise ValueError(f"ARG_EVAL_MAX_TOKENS[{model!r}] 는 1~{MAX_TOKENS_LIMIT} 정수여야 한다")
    return v


def _dns_label(s: str, limit: int = 63) -> str:
    return re.sub(r"[^a-z0-9-]", "-", s.lower()).strip("-")[:limit].strip("-")


def build_job_manifest(req: RunRequest, *, image: str, namespace: str = "arg-eval", api_url: str,
                       token_secret: tuple[str, str] = ("arg-eval-job-token", "token"),
                       model_secret: tuple[str, str] | None = ("arg-eval-model-key", "key"),
                       service_account: str | None = None, timeout_seconds: int = 3600,
                       cpu_limit: str = "1", memory_limit: str = "1Gi", gateway_url: str | None = None,
                       data_dir: str = "/opt/arg-data", cross_judge: str | None = None, max_tokens: int | None = None) -> dict:
    """일회성 평가 Job 매니페스트(순수 함수). 비밀값은 Secret 참조로만 들어가며 매니페스트에 값이 없다.
    data_dir: 평가 입력(labels.json·prompts/)이 있는 경로. eval 이미지가 /opt/arg-data 에 포함한다(#77). 예전 기본값 /work/data 는 빈 emptyDir 이라 모든 평가가 실패했다."""
    name = _dns_label(f"arg-eval-{req.run_id[:8]}-{req.run_id[-4:]}")
    env = [{"name": k, "value": v} for k, v in _job_env(req, api_url, None, {"ARG_OUT_DIR": "/work/out", "ARG_DATA_DIR": data_dir}).items()]
    env.append({"name": "ARG_API_TOKEN", "valueFrom": {"secretKeyRef": {"name": token_secret[0], "key": token_secret[1]}}})
    if gateway_url:
        # 모델 게이트웨이 주소(비밀 아님). 이것이 없으면 Job 은 arg.common 의 로컬 기본값(127.0.0.1:4000)으로 호출해 클러스터에서는 연결되지 않는다(#23).
        env.append({"name": "ARG_GATEWAY_URL", "value": gateway_url})
    if cross_judge:
        # 교차 판정 모델(#262). Job 은 API 파드 환경을 물려받지 않으므로 명시적으로 넘긴다. 없으면 arg run 기본값(gpt-6-luna)
        env.append({"name": "ARG_CROSS_JUDGE", "value": cross_judge})
    if max_tokens:
        # 에이전트 호출 출력 상한(#167). 없으면 Job 기본값 120. 추론 모델은 답 전에 추론 토큰을 써서 120 에 잘린다
        env.append({"name": "ARG_MAX_TOKENS", "value": str(max_tokens)})
    if model_secret:
        # 모델 게이트웨이(LiteLLM) 호출 키. optional=False 라 Secret 이 없으면 Pod 가 CreateContainerConfigError 로 즉시 실패한다(#73).
        # 예전에는 optional=True 라 Job 이 뜬 뒤 모델 호출 시점에 401 로 늦게 실패해 원인을 알기 어려웠다.
        # 이름·키는 ARG_EVAL_MODEL_SECRET / ARG_EVAL_MODEL_SECRET_KEY 로 정한다(기본 arg-eval-model-key / key).
        # 인증이 필요 없는 게이트웨이라면 이름을 빈 문자열로 주어 키 없이 실행한다(model_secret=None).
        env.append({"name": "ARG_GATEWAY_KEY", "valueFrom": {"secretKeyRef": {"name": model_secret[0], "key": model_secret[1], "optional": False}}})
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
        self.model_secret = _model_secret_from_env()
        self._problems: dict[str, str] = {}

    def _jobs(self) -> str:
        return f"{self._base}/apis/batch/v1/namespaces/{self.namespace}/jobs"

    def submit(self, req: RunRequest) -> str:
        manifest = build_job_manifest(req, image=self.image, namespace=self.namespace, api_url=self.api_url,
                                      service_account=self.service_account, timeout_seconds=self.timeout_seconds,
                                      gateway_url=_c.cfg("ARG_GATEWAY_URL") or None, model_secret=self.model_secret,
                                      cross_judge=req.cross_judge or _c.cfg("ARG_EVAL_CROSS_JUDGE") or None,
                                      max_tokens=max_tokens_for(req.model, _c.cfg("ARG_EVAL_MAX_TOKENS", "")))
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
        reason = self._find_problem(job_name)
        if reason:                          # 설정 오류로 Pod 가 시작하지 못하면 시간 초과를 기다리지 않고 바로 실패 처리한다(#73)
            self._problems[job_name] = reason       # Job 을 지우면 Pod 도 사라지므로 사유를 먼저 기억해 둔다
            self.cancel(job_name)
            return "failed"
        return "running"

    def problem(self, job_name: str) -> str | None:
        """시작하지 못한 사유(status() 가 감지해 기억한 것). 없으면 None."""
        return self._problems.get(job_name)

    def _find_problem(self, job_name: str) -> str | None:
        """Job 의 Pod 가 설정 오류(Secret/ConfigMap 없음 등)로 시작하지 못하면 사유 문자열, 아니면 None. 비밀값은 읽지 않는다.
        kubelet 이 주는 사유·메시지(예: 'secret "arg-eval-model-key" not found')만 쓰고 200자로 자른다."""
        try:
            code, body = self._http("GET", f"{self._base}/api/v1/namespaces/{self.namespace}/pods?labelSelector=job-name%3D{job_name}", None)
        except Exception:
            return None
        if code != 200:
            return None
        for pod in (body or {}).get("items", []):
            for cs in (pod.get("status") or {}).get("containerStatuses", []) or []:
                w = (cs.get("state") or {}).get("waiting") or {}
                if w.get("reason") in CONFIG_ERRORS:
                    return f"{w['reason']}: {str(w.get('message', ''))[:200]}"
        return None


CONFIG_ERRORS = ("CreateContainerConfigError", "InvalidImageName")


def _model_secret_from_env() -> tuple[str, str] | None:
    """ARG_EVAL_MODEL_SECRET(이름, 기본 arg-eval-model-key; 빈 문자열이면 키 없이 실행)과 ARG_EVAL_MODEL_SECRET_KEY(기본 key)."""
    name = os.environ.get("ARG_EVAL_MODEL_SECRET", "arg-eval-model-key")
    return (name, os.environ.get("ARG_EVAL_MODEL_SECRET_KEY", "key") or "key") if name else None


def build(name: str) -> Executor:
    if name == "local":
        return LocalExecutor()
    if name == "k8s":
        return KubernetesExecutor()
    raise ValueError(f"알 수 없는 실행기: {name!r} (noop|local|k8s)")
