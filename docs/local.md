# 로컬 Kubernetes 배포 가이드

> **상태: ✅ 검증 완료.** 로컬 k3d/OrbStack 단일 노드에 `helm install`로 ARG를 배포하고 `/readyz`(database:true)·E2E 38/38을 확인했다(2026-12-10, OrbStack K8s v1.36.5, main `2a6c94a`, 별도 namespace `arg-e2e-1210` 에 설치 후 삭제). **로컬이 ARG의 기본(local-first) 배포 대상이며, 클라우드 provider는 같은 절차를 각 환경에서 밟는 것이다.**

이 문서는 개발자 소유 로컬 Kubernetes(k3d, kind, minikube, OrbStack 등)에 ARG를 배포하는 방법이다. 코드를 몰라도 되는 **체험**은 배포가 아니라 [demo.md](demo.md)를 보라 — 그건 단일 컨테이너 데모다. 이 문서는 실제 Helm 배포 경로의 로컬 버전이다.

공통 절차는 [core 런북](runbook.md)을 따른다. 이 문서는 **로컬에서만 다른 점**만 적는다.

## 1. 클러스터
- k3d(권장, K3s 기반) / kind / minikube / OrbStack Kubernetes 중 하나. 단일 노드로 충분.
```sh
k3d cluster create arg-local
kubectl config current-context    # 의도한 로컬 컨텍스트인지 확인(클라우드 kubeconfig와 혼용 금지)
```

## 2. 이미지 (로컬 빌드 → 클러스터에 로드)
- 로컬 개발 기본 플랫폼은 워크스테이션 네이티브 arch(Apple Silicon = **arm64**). 로컬 클러스터도 같은 arch라 arch 불일치가 없다(#37).
- 레지스트리 없이 클러스터에 이미지를 넣는다.
```sh
docker build -f deploy/docker/Dockerfile --target api -t arg-api:dev .
docker build -f deploy/docker/Dockerfile --target eval -t arg-eval:dev .
docker build -f deploy/docker/Dockerfile.web -t arg-web:dev .
k3d image import arg-api:dev arg-eval:dev arg-web:dev -c arg-local   # kind 는 `kind load docker-image`
# OrbStack·Docker Desktop 의 Kubernetes 는 로컬 이미지를 그대로 쓰므로 이 줄이 필요 없다
```

## 3. 토큰·Secret
```sh
python scripts/make_dev_tokens.py   # scripts/secrets/tokens.{json,env} (git 제외)
```
로컬 opt-in PostgreSQL(`deploy/providers/local/values.yaml`의 `localPostgres.enabled=true`)이 `arg-db` Secret을 자동 생성하므로, DB Secret을 수동으로 만들 필요가 없다. API 토큰 Secret만 만든다:
```sh
kubectl create namespace arg-eval 2>/dev/null; true
kubectl create secret generic arg-api-tokens --from-file=tokens.json=scripts/secrets/tokens.json
kubectl -n arg-eval create secret generic arg-eval-job-token \
  --from-literal=token="$(grep ARG_E2E_TOKEN_EVAL scripts/secrets/tokens.env | cut -d= -f2)"
```

## 4. 배포 (helm, 로컬 값)
`deploy/providers/local/values.yaml`은 로컬 전용이다: `localPostgres.enabled=true`(ephemeral PostgreSQL + arg-db Secret 자동 생성), `image.allowTag=true`(로컬 빌드 태그 사용), `networkPolicy.enabled=false`(로컬 CNI가 NetworkPolicy를 지원 안 할 수 있음).
```sh
helm install arg deploy/helm/arg -f deploy/providers/local/values.yaml
```

## 5. 검증
```sh
kubectl rollout status deploy/arg-api
kubectl port-forward svc/arg-api 18000:8000 &
pip install pyyaml      # e2e.py·demo_seed.py 가 쓴다
# /healthz → ok, /readyz → database:true
set -a; . scripts/secrets/tokens.env; set +a
python scripts/e2e.py --api http://127.0.0.1:18000    # 38/38 통과 기대(2026-12-10, OrbStack K8s + 번들 PostgreSQL)
```

### 화면 열기
```sh
kubectl port-forward svc/arg-web 8080:8080
kubectl get secret arg-admin-bootstrap -o jsonpath='{.data.password}' | base64 -d; echo    # 임시 비밀번호
```
http://127.0.0.1:8080 에서 아이디 `admin` 과 위 비밀번호로 로그인하고 새 비밀번호로 바꾼다. 로컬 값은 `web.proxyApi=true` 라 웹이 `/v1`·`/auth` 를 API 로 넘긴다. 그래서 주소 하나로 로그인이 된다(2026-12-24 브라우저로 확인).

예시 데이터 한 바퀴(비교 → 결정 → 검토 큐, 모델 호출 없음):
```sh
python scripts/demo_seed.py --api http://127.0.0.1:8080 --email admin --password '<새 비밀번호>'
```

설치 후 **처음 뭘 해야 하는지**(토큰 발급·로그인·데이터 시드)는 [getting-started.md](getting-started.md)를 보세요.

## 로컬 vs 클라우드 차이 요약
| 항목 | 로컬 | 클라우드(provider) |
|---|---|---|
| 클러스터 | k3d/kind/OrbStack(개발자 소유) | IaaS 노드 + K3s 또는 관리형 K8s |
| arch | 워크스테이션 네이티브(보통 arm64) | 노드 arch(amd64/arm64). 불일치 주의(#37) |
| 이미지 로드 | `k3d image import` / `kind load` | 레지스트리 push 또는 노드 containerd import |
| DB | `localPostgres`(ephemeral) | 인프라 소유 DB 또는 단일 노드 localPostgres |
| NetworkPolicy | 보통 off(로컬 CNI 한계) | on(`kubeApiCidr` 등 실제 값 주입) |
| 네트워크 접근 | 직접 / port-forward | bastion·방화벽·egress 고려 |

## 클러스터 없이 빠른 확인 (개발자 smoke, 선택)

k3d 등 클러스터를 띄우기 전에, 단일 컨테이너로 API를 빠르게 확인할 수 있다(배포 경로가 아니라 개발자 smoke다 — 비개발자 체험은 [demo.md](demo.md)).

```bash
python scripts/make_dev_tokens.py   # scripts/secrets/tokens.{json,env} (git 제외)
docker run -d --name arg-pg --network <net> -e POSTGRES_USER=arg -e POSTGRES_DB=arg -e POSTGRES_PASSWORD=<pw> postgres:17
docker build -f deploy/docker/Dockerfile --target api -t arg-api:dev .
docker run --rm --network <net> -e ARG_DATABASE_URL=postgresql+psycopg://arg:<pw>@arg-pg:5432/arg arg-api:dev alembic upgrade head
docker run -d --network <net> -p 127.0.0.1:18000:8000 \
  -e ARG_DATABASE_URL=... -e ARG_API_TOKENS_FILE=/run/secrets/tokens.json \
  -v <abs path>/scripts/secrets/tokens.json:/run/secrets/tokens.json:ro \
  --read-only --tmpfs /tmp --cap-drop ALL arg-api:dev
set -a; . scripts/secrets/tokens.env; set +a; python scripts/e2e.py --api http://127.0.0.1:18000
```
PostgreSQL 17은 Zadara에서 도는 버전(17.11)과 맞춘 것이다.

## 관련 자료
- [core 런북](runbook.md), [인프라 설계](infra-design.md), [클라우드 배포 개요](cloud/README.md), [체험(배포 아님)](demo.md)
