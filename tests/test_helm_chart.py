"""Helm 차트 계약 시험. 클러스터가 없어 설치는 시험하지 못하고, `helm template` 으로 렌더링한 결과가 보안·배포 계약을 지키는지만 본다.
helm 이 없으면 건너뛴다(UNVERIFIED 로 보고)."""
import json
import pathlib
import re
import shutil
import subprocess

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
CHART = ROOT / "deploy" / "helm" / "arg"
HELM = shutil.which("helm")
pytestmark = pytest.mark.skipif(HELM is None, reason="UNVERIFIED: helm 이 설치되어 있지 않아 차트 시험을 건너뜀")

DIGESTS = ["--set", "image.api.digest=sha256:" + "a" * 64, "--set", "image.web.digest=sha256:" + "b" * 64,
           "--set", "image.eval.digest=sha256:" + "c" * 64]


PROVIDERS = ROOT / "deploy" / "providers"
LOCAL = PROVIDERS / "local" / "values.yaml"
ZADARA = PROVIDERS / "zadara" / "values.yaml"
# Zadara 설치 시 --set 으로 넣는 값(실제 IP 대신 시험용). values 파일에는 IP 를 쓰지 않으므로 이 값 없이는 렌더가 실패해야 한다.
ZADARA_SETS = ["--set", "networkPolicy.kubeApiCidr=10.9.9.9/32", "--set", "networkPolicy.externalDb.cidr=10.8.8.8/32"]
PROD = ROOT / "tests" / "fixtures" / "values-prod-contract.yaml"     # 운영 계약 상태(DB 비생성·netpol 켬·digest 고정). 실제 배포 값 파일과 분리했다


def render(*extra, values=None):
    cmd = [HELM, "template", "arg", str(CHART), "-n", "arg-app", *extra]
    if values:
        cmd += ["-f", str(values if isinstance(values, pathlib.Path) else CHART / values)]
    out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    return out


def docs(*extra, values=PROD):
    out = render(*DIGESTS, "--set", "networkPolicy.kubeApiCidr=10.9.9.9/32", "--set", "backup.restoreRehearsal.enabled=true", *extra, values=values)
    assert out.returncode == 0, out.stderr
    return [d for d in yaml.safe_load_all(out.stdout) if d]


def pod_specs(ds):
    for d in ds:
        if d["kind"] == "Deployment":
            yield d["metadata"]["name"], d["spec"]["template"]["spec"]
        elif d["kind"] == "Job":
            yield d["metadata"]["name"], d["spec"]["template"]["spec"]
        elif d["kind"] == "CronJob":
            yield d["metadata"]["name"], d["spec"]["jobTemplate"]["spec"]["template"]["spec"]


def test_chart_lints():
    out = subprocess.run([HELM, "lint", str(CHART), *DIGESTS], capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stdout + out.stderr


def test_install_fails_without_image_digest():
    out = render()
    assert out.returncode != 0 and "digest" in out.stderr


def test_all_workloads_are_locked_down():
    ds = docs()
    names = {n for n, _ in pod_specs(ds)}
    assert {"arg-api", "arg-web", "arg-migrate", "arg-db-backup", "arg-db-restore-check"} <= names
    for name, spec in pod_specs(ds):
        sc = spec.get("securityContext", {})
        assert sc.get("runAsNonRoot") is True and sc["seccompProfile"]["type"] == "RuntimeDefault", name
        for c in spec["containers"]:
            cs = c["securityContext"]
            assert cs["allowPrivilegeEscalation"] is False and cs["readOnlyRootFilesystem"] is True and cs["capabilities"]["drop"] == ["ALL"], name
            assert set(c["resources"]["limits"]) == {"cpu", "memory"} and set(c["resources"]["requests"]) == {"cpu", "memory"}, name
            assert not c["image"].endswith(":latest"), name
        if name != "arg-api":
            assert spec.get("automountServiceAccountToken") is False, name      # Kubernetes API 가 필요한 것은 API 뿐


def test_app_images_are_pinned_by_digest():
    ds = docs()
    for name, spec in pod_specs(ds):
        if name in ("arg-api", "arg-web", "arg-migrate"):
            assert "@sha256:" in spec["containers"][0]["image"], name
    api = next(s for n, s in pod_specs(ds) if n == "arg-api")["containers"][0]
    env = {e["name"]: e for e in api["env"]}
    assert env["ARG_EVAL_IMAGE"]["value"].endswith("c" * 64)          # 평가 Job 이미지도 digest


def test_no_secret_values_are_rendered():
    out = render(*DIGESTS, values=PROD)
    text = out.stdout
    for forbidden in ("postgresql://", "postgresql+psycopg://", "password:", "Bearer ", "sk-"):
        assert forbidden not in text
    ds = docs()
    api = next(s for n, s in pod_specs(ds) if n == "arg-api")["containers"][0]
    db = next(e for e in api["env"] if e["name"] == "ARG_DATABASE_URL")
    assert "value" not in db and db["valueFrom"]["secretKeyRef"]["name"] == "arg-db"      # 값이 아니라 Secret 참조뿐


def test_eval_rbac_is_minimal_and_job_cannot_reach_db():
    ds = docs()
    roles = [d for d in ds if d["kind"] == "Role"]
    assert len(roles) == 1 and roles[0]["metadata"]["namespace"] == "arg-eval"
    assert roles[0]["rules"] == [{"apiGroups": ["batch"], "resources": ["jobs"], "verbs": ["create", "get", "list", "delete"]},
                                 {"apiGroups": [""], "resources": ["pods"], "verbs": ["get", "list"]}]       # pods 는 읽기 전용(시작 실패 사유 표시용, #73)
    assert not any("secrets" in r["resources"] for r in roles[0]["rules"])                                      # Secret 은 읽을 수 없다
    assert not any(d["kind"] in ("ClusterRole", "ClusterRoleBinding") for d in ds)           # 클러스터 전역 권한 없음
    eval_np = next(d for d in ds if d["kind"] == "NetworkPolicy" and d["metadata"].get("namespace") == "arg-eval")
    assert "5432" not in json.dumps(eval_np)
    api_np = next(d for d in ds if d["kind"] == "NetworkPolicy" and d["metadata"]["name"] == "arg-api")
    assert any(p.get("port") == 5432 for r in api_np["spec"]["egress"] for p in r.get("ports", []))
    assert {"Ingress", "Egress"} <= set(next(d for d in ds if d["metadata"]["name"] == "arg-default-deny")["spec"]["policyTypes"])


# Cloud metadata (169.254.169.254) hands out instance credentials; CGNAT/loopback/"this network" are not public either.
NON_PUBLIC_V4 = {"0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16"}


@pytest.mark.parametrize("name,namespace", [("arg-api", "arg-app"), ("arg-eval-job", "arg-eval")])
def test_public_egress_excludes_metadata_and_non_public_ranges(name, namespace):
    ds = docs()
    np = next(d for d in ds if d["kind"] == "NetworkPolicy" and d["metadata"].get("namespace", "arg-app") == namespace
              and d["metadata"]["name"] == name)
    public = [b["ipBlock"] for r in np["spec"]["egress"] for b in r.get("to", [])
              if "ipBlock" in b and b["ipBlock"]["cidr"] == "0.0.0.0/0"]
    assert public, "expected a public egress rule"
    for block in public:
        assert NON_PUBLIC_V4 <= set(block.get("except", [])), block


def test_migration_runs_as_helm_hook_not_at_server_start():
    ds = docs()
    job = next(d for d in ds if d["kind"] == "Job" and d["metadata"]["name"] == "arg-migrate")
    assert job["metadata"]["annotations"]["helm.sh/hook"] == "pre-install,pre-upgrade"
    assert job["spec"]["template"]["spec"]["containers"][0]["command"] == ["alembic", "upgrade", "head"]
    api = next(s for n, s in pod_specs(ds) if n == "arg-api")["containers"][0]
    assert "command" not in api


def test_ingress_never_exposes_metrics_and_is_off_by_default():
    assert not any(d["kind"] == "Ingress" for d in docs())
    ds = docs("--set", "ingress.enabled=true", "--set", "ingress.host=arg.example.test")
    ing = next(d for d in ds if d["kind"] == "Ingress")
    paths = [p["path"] for r in ing["spec"]["rules"] for p in r["http"]["paths"]]
    assert "/metrics" not in paths                      # /metrics 는 외부로 절대 노출하지 않는다
    assert {"/v1", "/auth"} <= set(paths)               # API(/v1)와 세션 로그인(/auth, #83)은 API 로 라우팅돼야 한다
    # /auth 는 arg-api 로 가야 한다(web nginx 로 가면 405 — 세션 로그인 불가)
    auth_path = next(p for r in ing["spec"]["rules"] for p in r["http"]["paths"] if p["path"] == "/auth")
    assert auth_path["backend"]["service"]["name"] == "arg-api"


def test_local_values_render_with_tags_and_without_netpol():
    out = render(values=LOCAL)
    assert out.returncode == 0, out.stderr
    ds = [d for d in yaml.safe_load_all(out.stdout) if d]
    assert not any(d["kind"] == "NetworkPolicy" for d in ds)
    assert next(s for n, s in pod_specs(ds) if n == "arg-api")["containers"][0]["image"] == "arg-api:dev"


def test_install_fails_when_kube_api_cidr_missing_with_k8s_executor():
    # 운영 계약 값은 netpol on + executor k8s 이고 kubeApiCidr 가 비어 있다.
    # 가드가 없으면 Job 생성용 egress 가 조용히 누락된 채 설치된다(#8).
    out = render(*DIGESTS, values=PROD)
    assert out.returncode != 0 and "kubeApiCidr" in out.stderr


def test_install_fails_when_db_pod_labels_empty():
    out = render(*DIGESTS, "--set", "networkPolicy.kubeApiCidr=10.9.9.9/32",
                 "--set", "networkPolicy.dbPodLabels=null", values=PROD)
    assert out.returncode != 0 and "dbPodLabels" in out.stderr


def test_guards_do_not_affect_local_without_netpol():
    # 로컬은 netpol off 라 kubeApiCidr/dbPodLabels 가 비어도 설치가 막히지 않는다.
    out = render(values=LOCAL)
    assert out.returncode == 0, out.stderr


def test_local_postgres_renders_only_when_enabled():
    # 로컬 opt-in: enabled=true 면 영속 PostgreSQL(StatefulSet+PVC/Service)과 arg-db Secret 을 만든다(#14, PVC 전환).
    out = render("--set", "image.allowTag=true", "--set", "localPostgres.enabled=true", values=LOCAL)
    assert out.returncode == 0, out.stderr
    ds = [d for d in yaml.safe_load_all(out.stdout) if d]
    pg = [d for d in ds if d["metadata"].get("name") == "arg-postgres"]
    kinds = {d["kind"] for d in pg}
    assert {"StatefulSet", "Service"} <= kinds       # Deployment+emptyDir → StatefulSet+PVC 로 전환
    sts = next(d for d in pg if d["kind"] == "StatefulSet")
    # 영속성: volumeClaimTemplate(PVC)으로 helm upgrade 를 넘어 데이터가 보존된다
    vct = sts["spec"]["volumeClaimTemplates"]
    assert vct and vct[0]["metadata"]["name"] == "data" and vct[0]["spec"]["accessModes"] == ["ReadWriteOnce"]
    assert not any("emptyDir" in str(v) for v in sts["spec"]["template"]["spec"].get("volumes", []))
    secret = next(d for d in ds if d["kind"] == "Secret" and d["metadata"]["name"] == "arg-db")
    assert "postgresql+psycopg://" in secret["stringData"]["url"]
    # PG/Secret/Service 는 일반 리소스여야 한다(hook 이면 upgrade 마다 삭제·재생성되어 데이터가 사라진다)
    for d in pg + [secret]:
        ann = d["metadata"].get("annotations") or {}
        assert "helm.sh/hook" not in ann, f"{d['kind']}/{d['metadata']['name']} 에 hook 이 남아 있다"
    # migrate-job 은 로컬 PG 에서 post-install,pre-upgrade(최초 install 데드락 회피)
    migrate = next(d for d in ds if d["metadata"].get("name") == "arg-migrate")
    assert migrate["metadata"]["annotations"]["helm.sh/hook"] == "post-install,pre-upgrade"


def test_local_postgres_off_for_prod_contract():
    # 운영/zadara: 차트가 DB 를 만들거나 arg-db 를 자동 생성하지 않는다('infra owns the DB').
    ds = docs()
    pg_resources = [d for d in ds if d["metadata"].get("name") == "arg-postgres"
                    and d["kind"] in ("Deployment", "Service", "Secret", "StatefulSet")]
    assert pg_resources == []
    assert not any(d["kind"] == "Secret" and d["metadata"].get("name") == "arg-db" for d in ds)


def test_migrate_job_waits_for_db_only_in_local_mode():
    local = render("--set", "image.allowTag=true", "--set", "localPostgres.enabled=true", values=LOCAL)
    ld = [d for d in yaml.safe_load_all(local.stdout) if d]
    mig = next(d for d in ld if d["kind"] == "Job" and d["metadata"]["name"] == "arg-migrate")
    inits = mig["spec"]["template"]["spec"].get("initContainers", [])
    assert any(c["name"] == "wait-for-db" for c in inits)
    # zadara(외부 DB)에는 wait-for-db 가 없다
    mig_z = next(d for d in docs() if d["kind"] == "Job" and d["metadata"]["name"] == "arg-migrate")
    assert not mig_z["spec"]["template"]["spec"].get("initContainers")


def test_zadara_values_render_and_document_their_experimental_deviations():
    """deploy/providers/zadara/values.yaml 은 단일 노드 실험 배포용이다(PR #44). 렌더링이 되는지와, 운영 계약에서 벗어난 점을 시험이 명시적으로 기록한다.
    (이 시험이 실패하면 값 파일이 바뀐 것이므로 docs/ 의 설명과 함께 의도한 변경인지 확인한다.)
    2026-11-12: DB 를 클러스터 밖 DB 전용 VM 으로 옮겼다(docs/cloud/zadara.md 6절). 번들 PostgreSQL 은 더 이상 편차가 아니다."""
    out = render(*ZADARA_SETS, values=ZADARA)
    assert out.returncode == 0, out.stderr
    ds = [d for d in yaml.safe_load_all(out.stdout) if d]
    # 계약 준수: 차트는 DB 를 만들지 않고, API·migrate·백업이 모두 운영자가 만든 같은 Secret 을 읽는다
    assert not any(d["metadata"].get("name") == "arg-postgres" for d in ds)
    assert not any(d["kind"] == "Secret" and d["metadata"]["name"] == "arg-db" for d in ds)
    refs = {e["valueFrom"]["secretKeyRef"]["name"]
            for _, s in pod_specs(ds) for c in s["containers"] for e in c.get("env", [])
            if e["name"] == "ARG_DATABASE_URL" and "valueFrom" in e}
    assert refs == {"arg-db-external"}
    assert any(d["kind"] == "NetworkPolicy" for d in ds)                                               # 2단계(2026-11-12): netpol 켬
    api = next(s for n, s in pod_specs(ds) if n == "arg-api")["containers"][0]
    assert "@sha256:" not in api["image"]                                                              # 편차: digest 가 아니라 태그(레지스트리 없는 import)


# ---- #16: 외부 DB 상호배타, OTLP 헤더 Secret ------------------------------------------------------------------

def test_local_postgres_and_external_db_secret_are_mutually_exclusive():
    # 로컬 번들을 켠 채 API 가 다른 DB Secret 을 읽게 하면 조용한 불일치가 생기므로 설치를 막는다.
    out = render("--set", "image.allowTag=true", "--set", "localPostgres.enabled=true", "--set", "api.secrets.databaseUrl.name=my-external-db",
                 values=LOCAL)
    assert out.returncode != 0 and "localPostgres.enabled=true" in out.stderr and "external-db.md" in out.stderr
    # 외부 DB: 로컬 번들 끄고 Secret 이름만 바꾸면 정상 렌더, 로컬 postgres/Secret 은 만들어지지 않는다.
    ok = docs("--set", "api.secrets.databaseUrl.name=my-external-db")
    api = next(s for n, s in pod_specs(ok) if n == "arg-api")["containers"][0]
    db = next(e for e in api["env"] if e["name"] == "ARG_DATABASE_URL")
    assert db["valueFrom"]["secretKeyRef"]["name"] == "my-external-db"
    assert not any(d["metadata"].get("name") == "arg-postgres" for d in ok)


def test_otlp_is_off_by_default_and_headers_come_only_from_a_secret():
    api = next(s for n, s in pod_specs(docs()) if n == "arg-api")["containers"][0]
    names = {e["name"] for e in api["env"]}
    assert not any(n.startswith("OTEL_") for n in names)                                  # 기본: 꺼짐
    ds = docs("--set", "api.otlpEndpoint=https://otlp.example.test", "--set", "api.secrets.otlpHeaders.name=arg-otlp-headers")
    api = next(s for n, s in pod_specs(ds) if n == "arg-api")["containers"][0]
    env = {e["name"]: e for e in api["env"]}
    assert env["OTEL_EXPORTER_OTLP_ENDPOINT"]["value"] == "https://otlp.example.test"
    h = env["OTEL_EXPORTER_OTLP_HEADERS"]
    assert "value" not in h and h["valueFrom"]["secretKeyRef"] == {"name": "arg-otlp-headers", "key": "headers"}      # 값이 아니라 Secret 참조뿐
    only_endpoint = docs("--set", "api.otlpEndpoint=https://otlp.example.test")
    api = next(s for n, s in pod_specs(only_endpoint) if n == "arg-api")["containers"][0]
    assert "OTEL_EXPORTER_OTLP_HEADERS" not in {e["name"] for e in api["env"]}


def test_otlp_headers_without_endpoint_fail_instead_of_being_silently_ignored():
    out = render(*DIGESTS, "--set", "networkPolicy.kubeApiCidr=10.9.9.9/32", "--set", "api.secrets.otlpHeaders.name=arg-otlp-headers", values=PROD)
    assert out.returncode != 0 and "otlpEndpoint" in out.stderr


# ---- 로컬 번들 PostgreSQL + NetworkPolicy 조합(k3d 실측에서 발견한 결함) -----------------------------------------

def test_local_postgres_with_netpol_allows_only_app_pods_to_reach_the_db():
    """localPostgres.enabled + networkPolicy.enabled 일 때 default-deny 가 로컬 DB 파드에도 적용되어 API 가 DB 에 접속하지 못했다
    (k3d 에서 arg-api 가 Ready 가 되지 않음). 로컬 DB 파드로 향하는 5432 ingress 를 API·마이그레이션·백업 파드에만 허용해야 한다."""
    out = render("--set", "image.allowTag=true", "--set", "networkPolicy.enabled=true", "--set", "web.proxyApi=false",
                 "--set", "networkPolicy.kubeApiCidr=10.9.9.9/32", "--set", "backup.enabled=true", values=LOCAL)
    assert out.returncode == 0, out.stderr
    ds = [d for d in yaml.safe_load_all(out.stdout) if d]
    np = next(d for d in ds if d["kind"] == "NetworkPolicy" and d["metadata"]["name"] == "arg-postgres-local")
    assert np["spec"]["podSelector"]["matchLabels"] == {"app.kubernetes.io/name": "arg-postgres"} and np["spec"]["policyTypes"] == ["Ingress"]
    rule = np["spec"]["ingress"][0]
    assert rule["ports"] == [{"port": 5432, "protocol": "TCP"}]
    sources = {r["podSelector"]["matchLabels"]["app.kubernetes.io/name"] for r in rule["from"]}
    assert sources == {"arg-api", "arg-migrate", "arg-bootstrap-admin", "arg-db-backup"}                      # 웹·평가 Job 은 DB 에 접속할 수 없다
    assert not any("namespaceSelector" in r for r in rule["from"])                      # 다른 네임스페이스에서는 열지 않는다


def test_local_postgres_policy_is_absent_without_local_postgres_or_without_netpol():
    prod = docs()                                                                        # localPostgres 꺼짐 + netpol 켜짐(운영 계약)
    assert not any(d["metadata"].get("name") == "arg-postgres-local" for d in prod)
    local = render(values=LOCAL)                                          # localPostgres 켜짐 + netpol 꺼짐
    assert "arg-postgres-local" not in local.stdout


def test_prometheus_renders_only_when_enabled_and_is_internal_only():
    # 관측(#49): Grafana 는 없고 Prometheus 단독. 기본 off, enabled 면 StatefulSet+PVC(ClusterIP 전용).
    off = render(values=LOCAL)                                             # observability.prometheus 기본 off
    assert "arg-prometheus" not in off.stdout
    on = render("--set", "image.allowTag=true", "--set", "observability.prometheus.enabled=true",
                "--set", "networkPolicy.enabled=true", "--set", "networkPolicy.kubeApiCidr=10.0.0.1/32",
                "--set", "api.executor=noop", "--set", "web.proxyApi=false", values=LOCAL)
    ds = [d for d in yaml.safe_load_all(on.stdout) if d]
    prom = [d for d in ds if d["metadata"].get("name", "").startswith("arg-prometheus")]
    kinds = {d["kind"] for d in prom}
    assert {"StatefulSet", "Service", "ConfigMap", "NetworkPolicy"} <= kinds
    sts = next(d for d in prom if d["kind"] == "StatefulSet")
    assert sts["spec"]["volumeClaimTemplates"][0]["metadata"]["name"] == "data"           # 영속 PVC
    svc = next(d for d in prom if d["kind"] == "Service")
    assert svc["spec"]["type"] == "ClusterIP"                                             # 외부로 노출하지 않는다
    # NetworkPolicy: Prometheus ingress 는 arg-api 에서만 9090 허용
    np = next(d for d in prom if d["kind"] == "NetworkPolicy" and d["metadata"]["name"] == "arg-prometheus")
    ing = np["spec"]["ingress"][0]
    assert ing["ports"] == [{"port": 9090, "protocol": "TCP"}]
    assert {r["podSelector"]["matchLabels"]["app.kubernetes.io/name"] for r in ing["from"]} == {"arg-api"}


def test_prometheus_scrape_config_targets_arg_api_metrics():
    on = render("--set", "image.allowTag=true", "--set", "observability.prometheus.enabled=true", values=LOCAL)
    ds = [d for d in yaml.safe_load_all(on.stdout) if d]
    cm = next(d for d in ds if d["kind"] == "ConfigMap" and d["metadata"]["name"] == "arg-prometheus-config")
    cfg = yaml.safe_load(cm["data"]["prometheus.yml"])
    job = cfg["scrape_configs"][0]
    assert job["metrics_path"] == "/metrics"
    assert any("arg-api" in t for sc in job["static_configs"] for t in sc["targets"])


def test_model_key_secret_name_is_configurable_and_reaches_the_api_environment():
    api = next(sp for n, sp in pod_specs(docs()) if n == "arg-api")["containers"][0]
    env = {e["name"]: e.get("value") for e in api["env"]}
    assert env["ARG_EVAL_MODEL_SECRET"] == "arg-eval-model-key" and env["ARG_EVAL_MODEL_SECRET_KEY"] == "key"       # 기본값
    custom = next(sp for n, sp in pod_specs(docs("--set", "evalJob.modelKeySecret.name=my-key", "--set", "evalJob.modelKeySecret.key=token")) if n == "arg-api")["containers"][0]
    env = {e["name"]: e.get("value") for e in custom["env"]}
    assert env["ARG_EVAL_MODEL_SECRET"] == "my-key" and env["ARG_EVAL_MODEL_SECRET_KEY"] == "token"
    none = next(sp for n, sp in pod_specs(docs("--set", "evalJob.modelKeySecret.name=")) if n == "arg-api")["containers"][0]
    assert {e["name"]: e.get("value") for e in none["env"]}["ARG_EVAL_MODEL_SECRET"] == ""                       # 빈 이름 = 키 없이 실행


# ---- #72: 게이트웨이·외부 DB egress, 백업 파드 egress ---------------------------------------------------------

def policies(*extra, values=LOCAL, backup=True):
    out = render("--set", "image.allowTag=true", "--set", "networkPolicy.enabled=true", "--set", "web.proxyApi=false",
                 "--set", "networkPolicy.kubeApiCidr=10.9.9.9/32", "--set", f"backup.enabled={'true' if backup else 'false'}", *extra, values=values)
    assert out.returncode == 0, out.stderr
    return {d["metadata"]["name"] + ("@eval" if d["metadata"].get("namespace") == "arg-eval" else ""): d
            for d in yaml.safe_load_all(out.stdout) if d and d["kind"] == "NetworkPolicy"}


def egress_targets(policy):
    out = []
    for r in policy["spec"].get("egress", []):
        for t in r.get("to", []):
            out.append((t.get("ipBlock") or {}).get("cidr") or (t.get("namespaceSelector") or {}).get("matchLabels", {}).get("kubernetes.io/metadata.name"))
    return out


def test_every_network_policy_rule_has_the_right_shape():
    """실제 API 서버가 거부한 구조 결함(egress 규칙이 ingress 정책 안으로 들어감)을 렌더링 단계에서 잡는다: ingress 는 from/ports, egress 는 to/ports 만."""
    for name, p in policies("--set", "networkPolicy.gateway.namespace=gw", "--set", "networkPolicy.externalDb.cidr=10.8.8.8/32").items():
        types = set(p["spec"].get("policyTypes", []))
        for r in p["spec"].get("ingress", []):
            assert set(r) <= {"from", "ports"} and "Ingress" in types, name
        for r in p["spec"].get("egress", []):
            assert set(r) <= {"to", "ports"} and "Egress" in types, name


def test_defaults_add_no_gateway_or_external_db_rules():
    ps = policies()
    assert egress_targets(ps["arg-eval-job@eval"]) == ["kube-system", "arg-app", "0.0.0.0/0"]     # DNS, API, 공인 443 — 기존과 동일
    assert "10.8.8.8/32" not in str(ps) and "gw" not in egress_targets(ps["arg-api"])


def test_gateway_setting_opens_only_that_namespace_and_port_for_api_and_eval_jobs():
    ps = policies("--set", "networkPolicy.gateway.namespace=gw", "--set", "networkPolicy.gateway.podLabels.app=litellm", "--set", "networkPolicy.gateway.port=4000")
    for name in ("arg-api", "arg-eval-job@eval"):
        rule = next(r for r in ps[name]["spec"]["egress"] if any((t.get("namespaceSelector") or {}).get("matchLabels", {}).get("kubernetes.io/metadata.name") == "gw" for t in r["to"]))
        assert rule["to"][0]["podSelector"]["matchLabels"] == {"app": "litellm"} and rule["ports"] == [{"port": 4000, "protocol": "TCP"}], name
        assert egress_targets(ps[name]).count("0.0.0.0/0") == 1, name                              # 새로 0.0.0.0/0 을 열지 않는다
    assert "gw" not in egress_targets(ps["arg-migrate"]) and "gw" not in egress_targets(ps["arg-db-backup"])    # DB 용 파드에는 게이트웨이 규칙 없음


def test_external_db_setting_opens_one_cidr_and_port_for_api_migrate_and_backup_only():
    ps = policies("--set", "networkPolicy.externalDb.cidr=10.8.8.8/32", "--set", "networkPolicy.externalDb.port=6432")
    for name in ("arg-api", "arg-migrate", "arg-db-backup"):
        rule = next(r for r in ps[name]["spec"]["egress"] if any((t.get("ipBlock") or {}).get("cidr") == "10.8.8.8/32" for t in r["to"]))
        assert rule["ports"] == [{"port": 6432, "protocol": "TCP"}], name
    assert "10.8.8.8/32" not in egress_targets(ps["arg-eval-job@eval"])                           # 평가 Job 은 DB 로 나가지 못한다(기존 계약)


def test_backup_pods_get_their_own_egress_policy_only_when_backup_is_enabled():
    """default-deny 가 백업 파드에도 적용되어 DNS·DB 접속이 막혔다(k3d 실측: pg_dump Connection refused)."""
    ps = policies()
    bp = ps["arg-db-backup"]
    assert bp["spec"]["podSelector"]["matchLabels"] == {"app.kubernetes.io/name": "arg-db-backup"} and bp["spec"]["policyTypes"] == ["Egress"]
    assert egress_targets(bp) == ["kube-system", "arg-app"]                                        # DNS 와 DB 만
    assert "arg-db-backup" not in policies(backup=False)


def test_backup_scripts_wait_for_the_database_after_pod_start():
    """파드가 막 시작한 직후 몇 초는 NetworkPolicy 가 아직 적용되지 않아 접속이 거부된다(k3d 실측). 스크립트가 DB 를 기다려야 한다."""
    out = render("--set", "image.allowTag=true", "--set", "backup.enabled=true", values=LOCAL)
    cm = next(d for d in yaml.safe_load_all(out.stdout) if d and d["kind"] == "ConfigMap" and d["metadata"]["name"] == "arg-db-backup-scripts")
    assert "pg_isready" in cm["data"]["backup.sh"] and "pg_isready" in cm["data"]["restore_check.sh"]


# ---- 클라우드별 값(deploy/providers): 클라우드에서는 DB 를 클러스터 안에 두지 않는다 ---------------------------

@pytest.mark.parametrize("cloud", ["zadara", "aws", "gcp"])
def test_cloud_provider_values_never_bundle_postgres_and_share_one_db_secret(cloud):
    extra = ZADARA_SETS if cloud == "zadara" else [*DIGESTS, "--set", "networkPolicy.kubeApiCidr=10.9.9.9/32",
                                                   "--set", "networkPolicy.externalDb.cidr=10.8.8.8/32"]
    out = render(*extra, values=PROVIDERS / cloud / "values.yaml")
    assert out.returncode == 0, out.stderr
    ds = [d for d in yaml.safe_load_all(out.stdout) if d]
    assert not any(d["kind"] == "StatefulSet" and d["metadata"]["name"] == "arg-postgres" for d in ds)
    assert not any(d["kind"] == "Secret" and d["metadata"]["name"] == "arg-db" for d in ds)
    refs = {e["valueFrom"]["secretKeyRef"]["name"]
            for _, s in pod_specs(ds) for c in s["containers"] for e in c.get("env", [])
            if e["name"] == "ARG_DATABASE_URL" and "valueFrom" in e}
    assert refs == {"arg-db-external"}


def test_only_local_and_single_server_quickstart_enable_bundled_postgres():
    enabled = {p.parent.name for p in PROVIDERS.glob("*/values.yaml")
               if (yaml.safe_load(p.read_text(encoding="utf-8")).get("localPostgres") or {}).get("enabled")}
    assert enabled == {"local", "k3s"}      # k3s = 서버 1대 빠른 설치(체험·검증용, docs/cloud/quickstart.md)


# ---- NetworkPolicy + 클러스터 밖 DB (2026-11-12 리뷰 지적) --------------------------------------------------

ZADARA_STAGE2 = ZADARA_SETS


def _netpols(ds):
    return {d["metadata"]["name"]: d for d in ds if d["kind"] == "NetworkPolicy"}


def test_external_db_policies_open_only_the_db_cidr_and_never_the_in_cluster_db_pod():
    out = render(*ZADARA_STAGE2, values=ZADARA)
    assert out.returncode == 0, out.stderr
    pols = _netpols([d for d in yaml.safe_load_all(out.stdout) if d])
    for name in ("arg-api", "arg-migrate", "arg-db-backup", "arg-bootstrap-admin"):
        egress = pols[name]["spec"]["egress"]
        cidrs = [b["ipBlock"]["cidr"] for r in egress for b in r.get("to", []) if "ipBlock" in b]
        assert "10.8.8.8/32" in cidrs, name
        assert not any("podSelector" in b and "arg-postgres" in str(b) for r in egress for b in r.get("to", [])), name


def test_bootstrap_admin_job_has_its_own_post_hook_policy_with_dns_and_db():
    out = render(*ZADARA_STAGE2, values=ZADARA)
    pol = _netpols([d for d in yaml.safe_load_all(out.stdout) if d])["arg-bootstrap-admin"]
    assert pol["metadata"]["annotations"]["helm.sh/hook"] == "post-install,post-upgrade"
    assert pol["spec"]["podSelector"]["matchLabels"] == {"app.kubernetes.io/name": "arg-bootstrap-admin"}
    ports = {p["port"] for r in pol["spec"]["egress"] for p in r["ports"]}
    assert {53, 5432} <= ports


def test_ingress_namespace_reaches_web_and_api():
    out = render(*ZADARA_STAGE2, values=ZADARA)
    pols = _netpols([d for d in yaml.safe_load_all(out.stdout) if d])
    for name in ("arg-api", "arg-web"):
        assert "kube-system" in str(pols[name]["spec"]["ingress"]), name


def test_external_db_without_cidr_fails_loudly_when_netpol_is_on():
    pairs = list(zip(ZADARA_STAGE2[::2], ZADARA_STAGE2[1::2]))
    args = [x for flag, val in pairs if "externalDb" not in val for x in (flag, val)]
    out = render(*args, values=ZADARA)
    assert out.returncode != 0 and "externalDb.cidr" in out.stderr


def test_zadara_values_alone_refuse_to_render_without_operator_cidrs():
    # values 파일에는 실제 IP 를 쓰지 않는다. 설치 시 CIDR 을 빠뜨리면 netpol 이 조용히 틀린 채로 깔리지 않고 실패해야 한다.
    out = render(values=ZADARA)
    assert out.returncode != 0 and ("kubeApiCidr" in out.stderr or "externalDb.cidr" in out.stderr)


# ---- HTTPS(cert-manager + Traefik, 2026-11-12) ----------------------------------------------------------------

def test_ingress_renders_tls_and_provider_annotations():
    out = render(*ZADARA_SETS, "--set", "ingress.enabled=true", "--set", "ingress.host=example.test", values=ZADARA)
    assert out.returncode == 0, out.stderr
    ing = next(d for d in yaml.safe_load_all(out.stdout) if d and d["kind"] == "Ingress")
    assert ing["spec"]["tls"] == [{"hosts": ["example.test"], "secretName": "arg-tls"}]
    ann = ing["metadata"]["annotations"]
    assert ann["cert-manager.io/cluster-issuer"] == "letsencrypt-prod"
    assert "redirect-https" in ann["traefik.ingress.kubernetes.io/router.middlewares"]
    # HTTPS 이므로 데모용 비보안 쿠키는 꺼져 있어야 한다
    api = next(s for n, s in pod_specs([d for d in yaml.safe_load_all(out.stdout) if d]) if n == "arg-api")["containers"][0]
    assert not any(e["name"] == "ARG_INSECURE_COOKIES" and str(e.get("value")).lower() in ("1", "true") for e in api["env"])


def test_ingress_has_no_annotations_by_default():
    ds = docs("--set", "ingress.enabled=true", "--set", "ingress.host=example.test")
    ing = next(d for d in ds if d["kind"] == "Ingress")
    assert "annotations" not in ing["metadata"]


def test_acme_http01_policy_only_admits_the_ingress_namespace_on_solver_port():
    out = render(*ZADARA_SETS, values=ZADARA)
    pol = _netpols([d for d in yaml.safe_load_all(out.stdout) if d])["arg-acme-http01-solver"]
    assert pol["spec"]["podSelector"]["matchLabels"] == {"acme.cert-manager.io/http01-solver": "true"}
    assert pol["spec"]["policyTypes"] == ["Ingress"]
    rule = pol["spec"]["ingress"][0]
    assert rule["from"][0]["namespaceSelector"]["matchLabels"] == {"kubernetes.io/metadata.name": "kube-system"}
    assert rule["ports"] == [{"port": 8089, "protocol": "TCP"}]
    # 기본값(꺼짐)에서는 만들지 않는다
    assert "arg-acme-http01-solver" not in _netpols(docs())


# ---- 실제 클라이언트 IP(로그인 잠금 #126, 2026-11-12) ---------------------------------------------------------

def test_trusted_proxies_sets_forwarded_allow_ips_only_when_given():
    api = next(s for n, s in pod_specs(docs()) if n == "arg-api")["containers"][0]
    assert not any(e["name"] == "FORWARDED_ALLOW_IPS" for e in api["env"])          # 기본: 안 믿는다
    out = render(*ZADARA_SETS, values=ZADARA)
    api = next(s for n, s in pod_specs([d for d in yaml.safe_load_all(out.stdout) if d]) if n == "arg-api")["containers"][0]
    env = {e["name"]: e.get("value") for e in api["env"]}
    assert env["FORWARDED_ALLOW_IPS"] == "10.42.0.0/16"


def test_web_nginx_sends_security_headers_on_every_location():
    conf = (ROOT / "deploy" / "docker" / "nginx.conf").read_text(encoding="utf-8")
    code = "\n".join(l.split("#", 1)[0] for l in conf.splitlines())          # 주석 제외
    assert "server_tokens off" in code
    # location 안에 add_header 가 하나라도 있으면 server 단 보안 헤더가 그 location 에 상속되지 않는다
    for block in re.findall(r"location[^{]*\{([^}]*)\}", code):
        assert "add_header" not in block, block
    for header in ("Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options", "Referrer-Policy"):
        assert f"add_header {header}" in code
    csp = next(l for l in code.splitlines() if "Content-Security-Policy" in l)
    assert "'unsafe-inline'" not in csp and "'unsafe-eval'" not in csp and "frame-ancestors 'none'" in csp


def test_bundled_prometheus_can_scrape_api_metrics_under_netpol():
    out = render(*ZADARA_SETS, values=ZADARA)                       # zadara: netpol 켬 + 번들 Prometheus 켬
    api = _netpols([d for d in yaml.safe_load_all(out.stdout) if d])["arg-api"]
    sources = api["spec"]["ingress"][0]["from"]
    assert {"podSelector": {"matchLabels": {"app.kubernetes.io/name": "arg-prometheus"}}} in sources
    # 번들 Prometheus 를 끄면 그 허용도 없다
    off = render(*ZADARA_SETS, "--set", "observability.prometheus.enabled=false", values=ZADARA)
    api_off = _netpols([d for d in yaml.safe_load_all(off.stdout) if d])["arg-api"]
    assert "arg-prometheus" not in str(api_off["spec"]["ingress"])


def _api_env(ds):
    api = next(d for d in ds if d["kind"] == "Deployment" and d["metadata"]["name"].endswith("-api"))
    return {e["name"]: e.get("value") for e in api["spec"]["template"]["spec"]["containers"][0]["env"]}


def test_role_composition_defaults_off_and_is_on_for_zadara():
    assert _api_env(docs())["ARG_ROLE_COMPOSITION"] == "off"
    assert _api_env(docs(*ZADARA_SETS, values=ZADARA))["ARG_ROLE_COMPOSITION"] == "on"
    assert _api_env(docs("--set", "api.roleComposition=on"))["ARG_ROLE_COMPOSITION"] == "on"


def _bootstrap_command(*extra):
    ds = docs(*extra)
    job = next(d for d in ds if d["kind"] == "Job" and d["metadata"]["name"] == "arg-bootstrap-admin")
    return job["spec"]["template"]["spec"]["containers"][0]["command"]


@pytest.mark.parametrize("extra,expected", [
    ((), True),                                                          # default: on
    (("--set", "bootstrapAdmin.onlyIfNoAdmin=true"), True),
    (("--set", "bootstrapAdmin.onlyIfNoAdmin=false"), False),            # explicit false must not be overridden by the default
    (("--set", "bootstrapAdmin.revealPassword=console"), True),
    (("--set", "bootstrapAdmin.revealPassword=console", "--set", "bootstrapAdmin.onlyIfNoAdmin=false"), False),
])
def test_bootstrap_admin_only_if_no_admin_flag_follows_value(extra, expected):
    cmd = _bootstrap_command(*extra)
    assert ("--only-if-no-admin" in cmd) is expected
    assert "--if-not-exists" in cmd


# ---------------------------------------------------------------- GitHub App(웹훅 경로·환경 변수·비밀 마운트). 외부 443 egress 는 기존 externalEgressPorts 규칙을 쓴다
GH = ["--set", "api.githubApp.enabled=true", "--set", "api.githubApp.appId=12345", "--set", "api.githubApp.gatewayUrl=https://api.upstage.ai"]


def _api(ds):
    return next(d for d in ds if d["kind"] == "Deployment" and d["metadata"]["name"] == "arg-api")["spec"]["template"]["spec"]


def test_github_app_is_off_by_default_and_adds_nothing():
    ds = docs("--set", "ingress.enabled=true", "--set", "ingress.host=arg.example.test")
    c = _api(ds)["containers"][0]
    names = {e["name"] for e in c["env"]}
    assert not any(n.startswith("ARG_GITHUB") for n in names) and "ARG_GATEWAY_KEY" not in names
    assert all(v["name"] != "github-app" for v in _api(ds)["volumes"])
    ing = next(d for d in ds if d["kind"] == "Ingress")
    assert all(p["path"] != "/github" for p in ing["spec"]["rules"][0]["http"]["paths"])


def test_github_app_wires_env_secret_mount_and_ingress():
    ds = docs(*GH, "--set", "ingress.enabled=true", "--set", "ingress.host=arg.example.test")
    spec = _api(ds)
    c = spec["containers"][0]
    env = {e["name"]: e for e in c["env"]}
    assert env["ARG_GITHUB_APP_ID"]["value"] == "12345" and env["ARG_GATEWAY_URL"]["value"] == "https://api.upstage.ai"
    assert env["ARG_GITHUB_WEBHOOK_SECRET"]["valueFrom"]["secretKeyRef"] == {"name": "arg-github-app", "key": "webhook-secret"}
    assert env["ARG_GATEWAY_KEY"]["valueFrom"]["secretKeyRef"]["key"] == "gateway-key"
    assert env["ARG_GITHUB_APP_PRIVATE_KEY_FILE"]["value"] == "/run/secrets/github-app/private-key.pem"
    assert "value" not in env["ARG_GITHUB_WEBHOOK_SECRET"] and "value" not in env["ARG_GATEWAY_KEY"]         # 비밀값이 차트에 없다
    assert any(m["name"] == "github-app" and m["readOnly"] for m in c["volumeMounts"])
    vol = next(v for v in spec["volumes"] if v["name"] == "github-app")
    assert vol["secret"]["secretName"] == "arg-github-app" and vol["secret"]["defaultMode"] == 0o400
    ing = next(d for d in ds if d["kind"] == "Ingress")
    assert any(p["path"] == "/github" and p["backend"]["service"]["name"] == "arg-api" for p in ing["spec"]["rules"][0]["http"]["paths"])



def test_github_app_requires_app_id_and_gateway_url():
    out = render(*DIGESTS, "--set", "networkPolicy.kubeApiCidr=10.9.9.9/32", "--set", "api.githubApp.enabled=true", values=PROD)
    assert out.returncode != 0 and "appId" in out.stderr
    out = render(*DIGESTS, "--set", "networkPolicy.kubeApiCidr=10.9.9.9/32", "--set", "api.githubApp.enabled=true", "--set", "api.githubApp.appId=1", values=PROD)
    assert out.returncode != 0 and "gatewayUrl" in out.stderr


def test_github_app_does_not_duplicate_gateway_url_when_litellm_base_url_is_set():
    ds = docs("--set", "api.githubApp.enabled=true", "--set", "api.githubApp.appId=1", "--set", "api.upstream.litellmBaseUrl=http://gw.test:4000")
    names = [e["name"] for e in _api(ds)["containers"][0]["env"]]
    assert names.count("ARG_GATEWAY_URL") == 1


# ---------------------------------------------------------------- 클러스터 안 LiteLLM 게이트웨이(gateway.litellm, #324 의 인프라 부분)
LG = ["--set", "gateway.litellm.enabled=true", "--set", "gateway.litellm.image.digest=sha256:" + "d" * 64]


def _by(ds, kind, name):
    return next(d for d in ds if d["kind"] == kind and d["metadata"]["name"] == name)


def test_litellm_gateway_is_off_by_default_and_adds_nothing():
    ds = docs()
    assert not any(d["metadata"]["name"] == "arg-litellm" for d in ds if d.get("metadata"))
    api = _api(ds)["containers"][0]
    assert "ARG_GATEWAY_URL" not in {e["name"] for e in api["env"]}


def test_litellm_gateway_workload_is_locked_down_and_keys_come_from_secrets():
    ds = docs(*LG)
    dep = _by(ds, "Deployment", "arg-litellm")["spec"]["template"]["spec"]
    sc = dep["securityContext"]
    assert sc["runAsNonRoot"] is True and sc["runAsUser"] == 65532 and sc["seccompProfile"]["type"] == "RuntimeDefault"
    assert dep["automountServiceAccountToken"] is False
    c = dep["containers"][0]
    cs = c["securityContext"]
    assert cs["allowPrivilegeEscalation"] is False and cs["readOnlyRootFilesystem"] is True and cs["capabilities"]["drop"] == ["ALL"]
    assert c["image"].endswith("@sha256:" + "d" * 64) and set(c["resources"]["limits"]) == {"cpu", "memory"}
    env = {e["name"]: e for e in c["env"]}
    assert env["LITELLM_MASTER_KEY"]["valueFrom"]["secretKeyRef"] == {"name": "arg-litellm", "key": "master-key"}
    assert "value" not in env["LITELLM_MASTER_KEY"]                                                     # 키 값이 차트에 없다
    assert c["envFrom"] == [{"secretRef": {"name": "arg-litellm-provider-keys", "optional": True}}]      # 제공사 키는 Secret 에서만
    assert {m["name"] for m in c["volumeMounts"]} == {"config", "tmp"}


def test_litellm_config_lists_only_enabled_providers_and_never_contains_key_values():
    cfg = yaml.safe_load(_by(docs(*LG), "ConfigMap", "arg-litellm-config")["data"]["config.yaml"])
    names = [m["model_name"] for m in cfg["model_list"]]
    assert names == ["solar-pro4", "solar-mini4"]                                          # openai 는 기본 꺼짐: luna 가 목록에 없다
    pro = cfg["model_list"][0]["litellm_params"]
    assert pro["model"] == "openai/solar-pro4" and pro["api_base"] == "https://api.upstage.ai/v1" and pro["api_key"] == "os.environ/UPSTAGE_API_KEY"
    assert cfg["general_settings"]["master_key"] == "os.environ/LITELLM_MASTER_KEY"
    on = yaml.safe_load(_by(docs(*LG, "--set", "gateway.litellm.providers.openai.enabled=true"), "ConfigMap", "arg-litellm-config")["data"]["config.yaml"])
    luna = next(m for m in on["model_list"] if m["model_name"] == "gpt-6-luna")["litellm_params"]
    assert luna["model"] == "openai/gpt-6-luna" and luna["api_key"] == "os.environ/OPENAI_API_KEY" and "api_base" not in luna
    assert "input_cost_per_token" not in luna                                                # 단가를 모르면 비워 둔다(0 으로 두지 않는다)


def test_litellm_enabled_points_arg_and_network_policies_at_the_in_cluster_gateway():
    ds = docs(*LG, "--set", "api.githubApp.enabled=true", "--set", "api.githubApp.appId=1")
    env = [e for e in _api(ds)["containers"][0]["env"] if e["name"] == "ARG_GATEWAY_URL"]
    assert len(env) == 1 and env[0]["value"] == "http://arg-litellm.arg-app.svc:4000"                    # 중복 없이 한 번, GitHub App 도 같은 주소
    svc = _by(ds, "Service", "arg-litellm")["spec"]
    assert svc["ports"][0]["port"] == 4000 and svc["selector"] == {"app.kubernetes.io/name": "arg-litellm"}
    for pol in ("arg-api", "arg-eval-job"):
        np = _by(ds, "NetworkPolicy", pol)
        rule = next(r for r in np["spec"]["egress"] if any(p.get("port") == 4000 for p in r.get("ports", [])))
        t = rule["to"][0]
        assert t["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"] == "arg-app"
        assert t["podSelector"]["matchLabels"] == {"app.kubernetes.io/name": "arg-litellm"}, pol
    gw = _by(ds, "NetworkPolicy", "arg-litellm")["spec"]
    assert gw["policyTypes"] == ["Ingress", "Egress"] and gw["ingress"][0]["ports"] == [{"port": 4000, "protocol": "TCP"}]
    srcs = gw["ingress"][0]["from"]
    assert {"podSelector": {"matchLabels": {"app.kubernetes.io/name": "arg-api"}}} in srcs
    assert any(s.get("namespaceSelector", {}).get("matchLabels", {}).get("kubernetes.io/metadata.name") == "arg-eval" for s in srcs)


def test_explicit_gateway_settings_win_over_the_in_cluster_default():
    ds = docs(*LG, "--set", "api.upstream.litellmBaseUrl=http://other-gw.test:4000", "--set", "networkPolicy.gateway.namespace=gw",
              "--set", "networkPolicy.gateway.podLabels.app=fake-gw")
    env = [e for e in _api(ds)["containers"][0]["env"] if e["name"] == "ARG_GATEWAY_URL"]
    assert len(env) == 1 and env[0]["value"] == "http://other-gw.test:4000"
    np = _by(ds, "NetworkPolicy", "arg-api")
    rule = next(r for r in np["spec"]["egress"] if any(p.get("port") == 4000 for p in r.get("ports", [])))
    assert rule["to"][0]["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"] == "gw" and rule["to"][0]["podSelector"]["matchLabels"] == {"app": "fake-gw"}


def test_litellm_requires_a_pinned_image():
    out = render(*DIGESTS, "--set", "networkPolicy.kubeApiCidr=10.9.9.9/32", "--set", "gateway.litellm.enabled=true", values=PROD)
    assert out.returncode != 0 and "digest" in out.stderr


# ---------------------------------------------------------------- 모델·제공사 설정(/v1/llm)의 키 암호화 마스터 키
def test_secret_keys_env_is_absent_by_default_and_wired_from_a_secret_when_named():
    base = {e["name"] for e in _api(docs())["containers"][0]["env"]}
    assert "ARG_SECRET_KEYS" not in base and "ARG_LLM_ALLOW_PRIVATE_HOSTS" not in base
    ds = docs("--set", "api.secrets.secretKeys.name=arg-secret-keys", "--set", "api.llmAllowPrivateHosts=arg-litellm.arg-data.svc")
    env = {e["name"]: e for e in _api(ds)["containers"][0]["env"]}
    ref = env["ARG_SECRET_KEYS"]["valueFrom"]["secretKeyRef"]
    assert ref == {"name": "arg-secret-keys", "key": "keys"} and "value" not in env["ARG_SECRET_KEYS"]    # 값은 차트에 없다
    assert env["ARG_LLM_ALLOW_PRIVATE_HOSTS"]["value"] == "arg-litellm.arg-data.svc"


def _db_pods(ds):
    for name, spec in pod_specs(ds):
        for c in spec["containers"]:
            if any(e["name"] == "ARG_DATABASE_URL" for e in c.get("env", [])):
                yield name, spec, c


def test_db_ca_is_mounted_into_every_db_client_when_set():
    """#355: with database.caSecret every pod that reads ARG_DATABASE_URL can verify the server certificate."""
    pods = list(_db_pods(docs("--set", "database.caSecret.name=arg-db-ca")))
    assert sorted(n for n, _, _ in pods) == ["arg-api", "arg-bootstrap-admin", "arg-db-backup", "arg-db-restore-check", "arg-migrate"]
    for name, spec, c in pods:
        env = {e["name"]: e.get("value") for e in c["env"]}
        assert env.get("PGSSLROOTCERT") == "/etc/arg/db-ca/ca.crt", name
        assert {"name": "db-ca", "mountPath": "/etc/arg/db-ca", "readOnly": True} in c["volumeMounts"], name
        vol = next(v for v in spec["volumes"] if v["name"] == "db-ca")
        assert vol["secret"]["secretName"] == "arg-db-ca", name


def test_db_ca_renders_nothing_by_default():
    for name, spec, c in _db_pods(docs()):
        assert "PGSSLROOTCERT" not in {e["name"] for e in c["env"]}, name
        assert all(v["name"] != "db-ca" for v in spec.get("volumes", [])), name


# ---- 공개 전 첫 설치 점검: 번들 DB + NetworkPolicy(둘 다 차트 기본값)로 새 K3s 에 설치하면 API 가 DB 에 닿지 못했다 -------------

QUICKSTART = CHART.parents[1] / "providers" / "k3s" / "values.yaml"


def quickstart(*extra):
    out = render("--set", "networkPolicy.kubeApiCidr=10.9.9.9/32", "--set", "ingress.host=arg.example.com", *extra, values=QUICKSTART)
    assert out.returncode == 0, out.stderr
    return [d for d in yaml.safe_load_all(out.stdout) if d]


def _by(ds, kind, name):
    return next(d for d in ds if d["kind"] == kind and d["metadata"]["name"] == name)


@pytest.mark.parametrize("client", ["arg-api", "arg-migrate", "arg-bootstrap-admin"])
def test_quickstart_db_egress_points_at_the_release_namespace(client):
    np = _by(quickstart(), "NetworkPolicy", client)
    assert "arg-app" in egress_targets(np)      # render() 의 릴리스 네임스페이스. 번들 DB 는 항상 여기에 있다
    assert "arg-data" not in egress_targets(np)


def test_quickstart_migrate_policy_lives_in_the_same_hook_phase_as_the_job():
    ds = quickstart()
    policy, job = (_by(ds, k, "arg-migrate")["metadata"]["annotations"] for k in ("NetworkPolicy", "Job"))
    assert policy["helm.sh/hook"] == job["helm.sh/hook"]
    assert int(policy["helm.sh/hook-weight"]) < int(job["helm.sh/hook-weight"])


def test_web_api_proxy_is_opt_in_and_refuses_network_policy():
    assert not any(d["metadata"]["name"] == "arg-web-api-proxy" for d in quickstart())
    out = render(values=LOCAL)
    assert out.returncode == 0, out.stderr
    ds = [d for d in yaml.safe_load_all(out.stdout) if d]
    conf = _by(ds, "ConfigMap", "arg-web-api-proxy")["data"]["api.conf"]
    assert "proxy_pass http://arg-api:8000;" in conf
    pod = _by(ds, "Deployment", "arg-web")["spec"]["template"]["spec"]
    assert {"name": "api-proxy", "mountPath": "/etc/nginx/arg-locations", "readOnly": True} in pod["containers"][0]["volumeMounts"]
    bad = render("--set", "networkPolicy.enabled=true", "--set", "networkPolicy.kubeApiCidr=10.9.9.9/32", values=LOCAL)
    assert bad.returncode != 0 and "web.proxyApi" in bad.stderr
