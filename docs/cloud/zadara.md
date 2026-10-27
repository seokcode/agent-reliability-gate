# Zadara zCompute 배포 가이드

> **상태: ✅ 실제 배포·검증 완료.** 단일 노드 K3s에 ARG를 배포하고 `/readyz`(database:true)와 E2E 20/20을 확인했다. 아래는 그 과정에서 실제로 밟은 절차와 부딪힌 함정이다.

공통 절차(이미지 준비 → Secret → helm → 검증)는 [core 런북](../runbook.md)을 따른다. 이 문서는 **Zadara zCompute에서만 다른 점**만 설명한다.

Zadara zCompute는 **EC2 호환 IaaS**다. AWS의 관리형 서비스(ALB, API Gateway, 관리형 CD)는 없고, compute/network/volume 기본 레이어만 있다. 그래서 L7 진입점은 클러스터 내 Traefik Ingress로, CD는 self-hosted로 해결한다(#33, #34).

## 1. API 접근 (EC2 호환, aws CLI 불필요)

zCompute EC2 호환 API는 SigV4 서명으로 호출한다. 엔드포인트는 `/api/v2/aws/ec2`. 전용 CLI 없이 Python 표준 라이브러리(urllib + hmac)로 서명해 호출할 수 있다.

- 자격증명: `zadara_access_key` / `zadara_secret_key` (IaaS 키. **kubeconfig가 아니다**)
- 이 키들과 콘솔 로그인 정보는 **레포에 넣지 않는다**. 로컬 `.arg/zadara/` 또는 승인된 내부 채널에만 둔다.
- region=us-east-1, service=ec2 로 서명(EC2 호환 규약).

## 2. 네트워크 경로 (bastion 점프)

노드는 private 서브넷에 있고, **bastion(점프 호스트)** 을 통해서만 접근한다.

```
운영자 → (SSH:443) → bastion → (SSH:22 / kube:6443) → K3s 노드
```

- bastion SSH는 TCP **443**으로 받는다(관례). 허용된 운영자 `/32`만.
- K3s 노드로의 접근은 bastion에서 private IP로만.
- 실제 IP·인스턴스 ID는 내부 시트(**인프라 현황 → 접속 정보**)를 기준으로 한다. 레포에 복제하지 않는다.

### ⚠️ 함정 1 — bastion 보안그룹의 **egress** 화이트리스트

bastion SG의 **아웃바운드(egress)** 가 특정 노드 IP로만 열려 있을 수 있다. 새 노드를 만들면 bastion→새노드 트래픽이 egress에서 막혀, 노드가 죽은 것처럼 보인다(SYN은 나가는데 SYN-ACK 없음, 모든 TCP timeout). 인바운드 SG만 보고 판단하면 함정에 빠진다.

진단: bastion에서 `ss -tan dst <노드IP>`가 `SYN-SENT`에 머물고, `nstat`에 `TcpSynRetrans` 증가. 해결: bastion SG egress에 노드 IP의 22/6443 허용 추가.

```sh
# EC2 호환 API (SigV4) 예시 액션
AuthorizeSecurityGroupEgress GroupId=<bastion SG> \
  IpPermissions.1.IpProtocol=tcp IpPermissions.1.FromPort=22 IpPermissions.1.ToPort=22 \
  IpPermissions.1.IpRanges.1.CidrIp=<새 노드 private IP>/32
```

### ⚠️ 함정 2 — egress 인터넷과 EIP

VPC에 IGW가 attach돼 있어도, 노드가 외부로 나가려면 **Elastic IP가 필요**하다(1:1 NAT 성격). EIP 없는 노드는 cloud-init의 외부 접근(apt 등)이 지연될 수 있다. 또한 k3s SG의 **DNS(53) egress가 내부 대역으로만** 열려 있으면 외부 이름 해석이 실패한다 — 80/443이 열려 있어도 egress가 안 되는 것처럼 보인다. 노드에서 K3s/이미지를 당기려면 egress(443) + 외부 DNS가 되는지 먼저 확인한다.

## 3. 노드 준비

### 인스턴스
- 최소 타입(예: 2 vCPU / 4 GiB). AMI는 순정 Ubuntu LTS로 검증.
- keypair는 **생성 시에만 private key를 받을 수 있다**(재조회 불가). 분실하면 실행 중 노드엔 들어갈 수 없다 — 그때는 새 keypair로 **새 노드를 띄우는 것**이 가장 깨끗하다(운영 노드 stop/볼륨 조작보다 리스크 작음).
- 생성 직후 EIP를 연결한다(함정 2).

### 디스크
- 순정 Ubuntu 루트가 작을 수 있다(~3 GiB). K3s + 이미지 + DB에는 부족하다.
- **추가 볼륨(예: 20 GiB)을 붙여 `/var/lib/rancher`에 마운트**한다. K3s 데이터·컨테이너 이미지가 이 볼륨에 쌓인다.

```sh
sudo mkfs.ext4 -L k3s-data /dev/vdb
echo "UUID=$(sudo blkid -s UUID -o value /dev/vdb) /var/lib/rancher ext4 defaults,noatime 0 2" | sudo tee -a /etc/fstab
sudo mkdir -p /var/lib/rancher && sudo mount /var/lib/rancher
```

### K3s 설치
노드 egress가 되면 온라인 설치가 가장 간단하다. Traefik(L7 Ingress)은 기본 포함이므로 유지한다.

```sh
curl -sfL https://get.k3s.io | sudo sh -s - --write-kubeconfig-mode 644
```

## 4. 로컬에서 kubectl (bastion 터널)

노드 `/etc/rancher/k3s/k3s.yaml`을 받아 server를 로컬 터널 포트로 바꾼다.

```sh
# 터널: 로컬 16443 → 노드 6443 (bastion 경유)
ssh -f -N -i .arg/zadara/<bastion-key> -p 443 \
  -L 16443:<노드 private IP>:6443 ubuntu@<bastion public IP>

# kubeconfig 의 server 를 https://127.0.0.1:16443 로 수정해 사용
KUBECONFIG=.arg/zadara/k3s-zadara.yaml kubectl get nodes
```

## 5. 이미지 전달 (레지스트리 없이)

GHCR push 권한이 없으면 로컬 빌드 이미지를 노드 containerd에 직접 import한다(#38). **멀티클라우드 중립을 위해 이미지 이름에 개인 계정/레지스트리 접두사를 넣지 않는다** — CRI가 `docker.io/library/*`로 정규화한다.

### ⚠️ 함정 3 — 아키텍처 일치 (#37)

**macOS(arm64)에서 빌드한 이미지는 amd64 노드에서 CRI가 조용히 무시**하고 레지스트리 pull로 폴백한다(`ctr images list`엔 보이나 `crictl images`엔 안 보임). 노드 arch에 맞춰 빌드하고, 플랫폼을 명시해 import한다.

```sh
# 노드 arch 확인
ssh ... "uname -m"            # x86_64 → linux/amd64

# 로컬: 노드 arch 로 빌드 (레지스트리 접두사 없는 중립 이름)
docker buildx build --platform linux/amd64 -f deploy/docker/Dockerfile --target api -t arg-api:zadara --load .
docker save arg-api:zadara | gzip > api.tar.gz

# 전송(bastion 경유) 후 노드에서 플랫폼 명시 import
gunzip -c api.tar.gz | sudo k3s ctr -n k8s.io images import --platform linux/amd64 -

# 검증: crictl 에 보여야 한다(안 보이면 arch 불일치)
sudo k3s crictl images | grep arg-
```

helm values에서 `image.allowTag=true` + `tag=zadara` + `pullPolicy=IfNotPresent`로 import된 이미지를 쓴다(레지스트리 pull 없음).

> 위 빌드→save→전송→import 과정은 [`deploy/registryless/`](../../deploy/registryless/README.md) 스크립트로 자동화돼 있다(#38). 앱 업데이트 재배포는 `redeploy.sh`가 import + `helm upgrade`까지 한 번에 한다(#41).

### 레지스트리(GHCR)를 쓰는 정식 경로

레지스트리 push 권한이 있으면(현재는 `write:packages` 부재, #39), Zadara 배포의 이미지 레지스트리로 GitHub Container Registry(GHCR)를 쓴다. AWS는 ECR, GCP는 Artifact Registry를 쓰듯 — 레지스트리는 provider 선택 사항이다.

이미지 이름(우리 Zadara 경로 기준):

| 컴포넌트 | GHCR 이미지 |
|---|---|
| ARG Web | `ghcr.io/<owner>/arg-web` |
| ARG API | `ghcr.io/<owner>/arg-api` |
| (선택) 평가 러너 | `ghcr.io/<owner>/arg-eval-runner` |

**배포는 불변 digest로** 한다(`latest` 금지). 사람이 읽을 태그(`sha-<commit>`, release 버전)는 탐색용으로만.

```yaml
image: ghcr.io/<owner>/arg-api@sha256:<verified-digest>
```

워크스테이션에서 push 할 때는 classic PAT의 `write:packages`(또는 CI의 job-scoped `packages: write`)를 쓴다. 토큰은 로컬 secret manager나 추적되지 않는 환경변수에만 두고 Git·shell history·명령 리터럴·공유 문서에 넣지 않는다.

```bash
export IMAGE="ghcr.io/<owner>/arg-api"
export TAG="sha-$(git rev-parse --short=12 HEAD)"
printf 'GHCR token: '; read -r -s GHCR_TOKEN; printf '\n'
printf '%s' "$GHCR_TOKEN" | docker login ghcr.io --username "<github-username>" --password-stdin
# 멀티아키로 빌드·push (노드 arch 무관하게 쓰이도록, #37)
docker buildx build --platform linux/amd64,linux/arm64 \
  --file deploy/docker/Dockerfile --target api --tag "$IMAGE:$TAG" --push .
docker buildx imagetools inspect "$IMAGE:$TAG"
docker logout ghcr.io; unset GHCR_TOKEN
```

CI에서 push 하는 경로는 release-gate 통과 후 `packages: write` 권한으로 게시한다(워크플로는 `.github/workflows/publish-images.yml`, 스코프 정리는 #39).

### K8s에서 private GHCR pull

새 GHCR 패키지는 기본 private다. private면 `read:packages` 전용 토큰으로 네임스페이스-scoped pull secret을 만든다(토큰을 shell history·YAML에 남기지 않는다).

```bash
set -eu
export DOCKER_CONFIG="$(mktemp -d)"; trap 'rm -rf "$DOCKER_CONFIG"' EXIT
printf '%s' "$GHCR_READ_TOKEN" | docker --config "$DOCKER_CONFIG" login ghcr.io --username "<user>" --password-stdin
kubectl -n arg-data create secret generic ghcr-pull \
  --from-file=.dockerconfigjson="$DOCKER_CONFIG/config.json" \
  --type=kubernetes.io/dockerconfigjson --dry-run=client -o yaml | kubectl apply -f -
```

values에서 `image.pullSecrets: [ghcr-pull]`로 참조한다. public 패키지면 pull secret은 생략한다(단, public 전환은 되돌릴 수 없으니 내용 검토 후 공개).

## 6. 배포 (helm)

단일 노드라 `localPostgres.enabled=true`로 클러스터 내 PostgreSQL을 쓰고, 릴리스 네임스페이스를 `arg-data`로 두어 networkPolicy의 `dbNamespace`와 일치시킨다. 실제 외부 DB로 바꾸면 `localPostgres=false`로 하고 운영자가 `arg-db` Secret을 공급한다.

```sh
# 네임스페이스·Secret (비밀값은 로컬에서만)
kubectl create namespace arg-data; kubectl create namespace arg-eval
kubectl -n arg-data create secret generic arg-api-tokens --from-file=tokens.json=scripts/secrets/tokens.json
kubectl -n arg-eval create secret generic arg-eval-job-token --from-literal=token="<evaluator token>"

# 설치
helm install arg deploy/helm/arg -f deploy/helm/arg/values-zadara.yaml -n arg-data
```

`values-zadara.yaml`은 이미지(중립 이름:zadara 태그)·localPostgres·networkPolicy 기본값을 담는다. 2단계로 networkPolicy를 켤 때 `--set networkPolicy.enabled=true --set networkPolicy.kubeApiCidr=<노드 private IP>/32`.

### DB 영속성 — StatefulSet + PVC (재배포해도 데이터 보존)

`localPostgres`는 **StatefulSet + PVC(`volumeClaimTemplate`, `local-path`)**로 뜬다. 일반 리소스라 `helm upgrade`를 해도 PG 파드·볼륨이 유지되고 데이터(사용자·프로젝트·감사로그)가 **보존**된다. 마이그레이션은 `migrate` hook(`post-install,pre-upgrade`)이 새 리비전만 `alembic upgrade head`로 적용한다. **따라서 재배포마다 수동 `pg_dump`를 뜰 필요가 없다.**

> 이전 구조는 PG가 helm hook + `emptyDir`라 `helm upgrade`마다 삭제·재생성되어 데이터가 전멸했다. 아래 1회성 전환으로 PVC 기반으로 바꾼다.

**⚠ 1회성 전환 (emptyDir → PVC, 최초 1번만)**

기존 릴리스에 hook 으로 만들어진 PG 리소스는 Helm 소유 메타데이터가 없어 그대로 upgrade 하면 `invalid ownership metadata` 로 실패하거나 옛 파드가 고아로 남아 Service 가 트래픽을 나눠 보낸다. 다음 순서로 전환한다(기존 데이터는 버리는 전제 — 데모 데이터뿐일 때):

```sh
# 1) 기존 hook 리소스 제거(새 일반 리소스와 이름 충돌·고아 방지)
kubectl -n arg-data delete deploy/arg-postgres svc/arg-postgres secret/arg-db job/arg-migrate --ignore-not-found
# 2) hook 없이 PG StatefulSet+PVC 먼저 생성(migrate 는 아직 안 돎 → pre-upgrade 데드락 회피)
helm -n arg-data upgrade arg deploy/helm/arg -f deploy/helm/arg/values-zadara.yaml <...--set 이미지/ingress...> --no-hooks --wait
# 3) 정상 upgrade(이번엔 pre-upgrade migrate 가 준비된 DB 에 스키마 적용)
helm -n arg-data upgrade arg deploy/helm/arg -f deploy/helm/arg/values-zadara.yaml <...--set...> --wait
# 4) 확인: PVC 가 Bound, 데이터는 이후 upgrade 에서 보존된다
kubectl -n arg-data get sts,pvc | grep postgres
```

보존을 로컬 k3d(`k3d-arg-local`)에서 실증함: 전환 후 프로젝트 1건을 넣고 `helm upgrade`를 재실행했을 때 PVC 볼륨 ID가 동일하게 유지되고 행이 그대로 남았다.

**이후 재배포(정상 경로)** — 전환이 끝나면 `redeploy.sh`(또는 `helm upgrade`)만으로 충분하다. PG·PVC 는 유지되고 migrate 가 새 리비전만 적용한다.

**주의**
- `volumeClaimTemplate`의 `size`/`storageClass`는 생성 후 바꿀 수 없다(바꾸려면 `kubectl delete sts arg-postgres --cascade=orphan` 후 재배포).
- `POSTGRES_PASSWORD`는 최초 initdb 때만 적용된다. 데이터가 보존되므로 이후 values 의 password 를 바꿔도 DB 비밀번호는 그대로다(바꾸려면 `ALTER USER` 직접 실행).
- 전환 지점을 넘는 `helm rollback`은 금지(StatefulSet 이 사라지고 빈 DB 로 붙을 수 있다). 롤백은 전환 이후 리비전 사이에서만.

## 7. 검증

```sh
kubectl -n arg-data port-forward svc/arg-api 18000:8000
# /healthz → {"status":"ok"}, /readyz → {"database":true,...}
set -a; . scripts/secrets/tokens.env; set +a
python3 scripts/e2e.py --api http://127.0.0.1:18000   # 33/33 통과 기대(결정 흐름 + 검토 큐·점수 척도)
```

## 8. 웹 UI 공개 (Traefik Ingress + nip.io)

ARG 웹을 브라우저로 쓰려면 Ingress를 켠다. 웹(`/`)과 API(`/v1`,`/docs`)가 **단일 host로 same-origin** 서빙되어 CORS가 필요 없다.

- **web 이미지의 `VITE_ARG_API_URL`을 접속 host와 같게** 빌드한다. ⚠ **비우면 정적 데모 화면(App.tsx)으로 빌드되어 로그인·탭·관측이 없다** — 운영 콘솔(ApiApp.tsx)을 쓰려면 반드시 접속 host 를 준다(`push-images.sh` 는 `ARG_WEB_API_URL` 로 받는다).
  ```sh
  docker buildx build --platform linux/amd64 -f deploy/docker/Dockerfile.web \
    --build-arg VITE_ARG_API_URL=http://<EIP>.nip.io -t arg-web:<tag> --load .
  # → save/import (5절과 동일)
  ```
- 실 DNS가 없으면 **`<EIP>.nip.io`**(공개 와일드카드 DNS, EIP를 그대로 해석)를 host로 쓴다.
  ```sh
  helm upgrade arg deploy/helm/arg -f deploy/helm/arg/values-zadara.yaml -n arg-data \
    --set ingress.enabled=true --set ingress.className=traefik \
    --set ingress.host=<EIP>.nip.io --reuse-values
  ```
- **SG 80/443은 0.0.0.0/0이 아니라 운영자 IP/32로만** 연다(#40):
  ```
  AuthorizeSecurityGroupIngress GroupId=<k3s SG> IpProtocol=tcp FromPort=80 ToPort=80 CidrIp=<내 IP>/32
  ```
- 접속: `http://<EIP>.nip.io`. **사람은 자체 세션 로그인**(이메일/비밀번호, #83) — `arg user create-admin` 으로 관리자를 만든 뒤 웹에서 로그인한다. CI·머신은 API 키(Bearer). OIDC 는 후속.
  - ⚠ HTTP(비 TLS nip.io) 데모에서는 세션 쿠키의 `Secure`/`__Host-` 가 브라우저에 저장되지 않으므로 **`--set api.insecureCookies=true --set api.publicOrigin=http://<EIP>.nip.io`** 를 준다(데모 전용; 실 TLS 도입 시 둘 다 해제). ingress 는 `/auth` 도 API 로 라우팅한다(세션 로그인 경로).
- 검증: `python3 scripts/e2e.py --api http://<EIP>.nip.io` → 33/33(결정 흐름 + 검토 큐). 관측은 로그인 후 '관측' 탭에서 확인.

> ⚠️ `nip.io`는 외부 공개 DNS다. 민감 환경은 실 DNS/사내 DNS를 쓰고, IP 변경 시 SG와 host를 갱신한다.

## PostgreSQL 접속 (개발용)

ClusterIP 전용, 외부 5432 비공개. 로컬에서 port-forward로만 접근한다.

```sh
kubectl -n arg-data port-forward --address 127.0.0.1 svc/arg-postgres 25432:5432
# 별도 터미널: 로컬 전용 비밀정보로 접속(값·history 노출 금지)
set -a; source .arg/zadara/developer-db.env; set +a
psql "$DATABASE_URL" -c "SELECT current_database(), current_user, version();"
```

DB 비밀번호·연결 문자열은 `.arg/zadara/developer-db.env`(0600, git 제외)와 승인된 내부 시트에만 둔다. `kubectl get secret -o yaml`로 Secret 값을 출력하지 않는다.

## 운영상 미완료 (Zadara 환경 기준)

- 단일 PostgreSQL·단일 K3s 노드 → **비HA**. 노드 장애 시 복구 없음. (DB 데이터는 PVC 로 재배포에는 보존되나, 노드/디스크 장애는 별개다.)
- `pg_dump` CronJob + PVC(`backup.enabled=true`)는 있으나 외부 백업 target·복구 rehearsal 상시화는 미구성. 데이터 디스크만으로는 백업이 아니다.
- PostgreSQL TLS(`sslmode=disable`)·외부 Secret Manager 미연동.
- k3s SG가 80/443을 `0.0.0.0/0`에 개방 → 공개 운영이 아니면 축소 권장(#40).
- 멀티아키 이미지·레지스트리 push 경로·재배포 자동화는 #37/#38/#39/#41에서 다룬다.

제한된 개발/검증용 배포 경로이며 production-ready를 의미하지 않는다.

## 관련 자료

- [core 런북](../runbook.md), [인프라 설계](../infra-design.md), [provider 가이드 개요](README.md)
- 내부 접속 주소·작업 상태: Google Sheet **인프라 현황 → 접속 정보** 탭
