# Zadara zCompute 배포 가이드

> **상태: ✅ 실제 배포·운영 중.** 단일 노드 K3s + 클러스터 밖 DB VM, Let's Encrypt HTTPS 공개. 공개 URL 경유 E2E 38/38(2026-12-10, main `98aec25`, Helm rev 52). DB 연결은 `sslmode=verify-full`([db-protection.md](../db-protection.md)). 아래는 그 과정에서 실제로 밟은 절차와 부딪힌 함정이다.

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

DB 는 **클러스터 밖**에 둔다('infra owns the DB'). Zadara zCompute 에는 관리형 PostgreSQL 이 없으므로(아래 6.1) 같은 VPC 의 **DB 전용 VM** 에 PostgreSQL 을 두고, 차트는 `localPostgres.enabled=false` 로 운영자가 만든 Secret `arg-db-external` 을 쓴다. 번들 `localPostgres` 는 로컬 체험 전용이다.

```sh
# 네임스페이스·Secret (비밀값은 로컬에서만)
kubectl create namespace arg-data; kubectl create namespace arg-eval
kubectl -n arg-data create secret generic arg-api-tokens --from-file=tokens.json=scripts/secrets/tokens.json
kubectl -n arg-eval create secret generic arg-eval-job-token --from-literal=token="<evaluator token>"
# DB 연결 문자열(6.2 에서 만든 DB VM). 값은 파일/stdin 으로 넣고 명령줄·history 에 남기지 않는다
printf '%s' "$ARG_DB_URL" | kubectl -n arg-data create secret generic arg-db-external --from-file=url=/dev/stdin   # 끝 개행 없이. postgresql+psycopg://arg_app:<pw>@<DB VM IP>:5432/arg?sslmode=require

# 설치
helm install arg deploy/helm/arg -f deploy/providers/zadara/values.yaml -n arg-data
```

`deploy/providers/zadara/values.yaml`은 이미지(중립 이름)·외부 DB Secret·networkPolicy 기본값을 담는다. NetworkPolicy 는 켜져 있다(2026-11-12). 설치 시 `--set networkPolicy.kubeApiCidr=<노드 private IP>/32 --set networkPolicy.externalDb.cidr=<DB VM private IP>/32` 를 반드시 준다(빠뜨리면 렌더 실패). 끄면 flannel 이 파드 트래픽을 노드 IP 로 SNAT 하므로 DB VM 의 '노드 /32 만 허용'이 사실상 '클러스터의 모든 파드 허용'이 된다.

적용 후 실측(2026-11-12): Ingress→web/API 200, API→DB VM·kube-apiserver·Prometheus 연결, 백업 CronJob 덤프 성공, migrate·bootstrap hook 성공, eval Job→API 연결, **eval Job→DB VM 차단**.

### 6.1 Zadara 에서 쓸 수 있는 DB 선택지 (2026-11-12 확인)

콘솔 계정의 프로젝트 범위 토큰으로 `/api/v2/engines` 를 조회한 결과, 켜져 있는 관리형 엔진은 Kubernetes 1.16·Docker Registry·LBaaS·VPC DNS·NAT 뿐이었다. DB 서비스(`dbc-manager`) 프로필은 모두 `enabled: false` 이고 DB 이미지는 MySQL 8.0 하나뿐이라 **관리형 PostgreSQL 은 쓸 수 없다**. 그래서 DB 전용 VM 을 쓴다. 다른 클라우드는 관리형(RDS, Cloud SQL 등)을 우선한다([external-db.md](../external-db.md)).

### 6.2 DB 전용 VM (최소 사양)

| 항목 | 값 | 이유 |
|---|---|---|
| 인스턴스 | `z2.medium`(1 vCPU, 약 2 GiB) | 현재 데이터 수십 MB |
| 부트 디스크 | Ubuntu 24.04, 10 GiB | 기본 3 GiB 루트는 자동 업데이트만으로 찬다(아래 함정 4) |
| 데이터 볼륨 | 별도 10 GiB `gp2`, `/var/lib/postgresql` 에 마운트(`nofail`) | 볼륨 스냅샷으로 백업, VM 교체 시 볼륨만 옮김 |
| 네트워크 | ARG 서브넷 사설 IP, **공개 IP 없음** | 설치 중에만 임시 EIP, 끝나면 해제 |
| 보안그룹 | 인바운드 5432 ← K3s 노드 `/32`, 22 ← bastion `/32` | 그 외 없음 |
| PostgreSQL | 17(PGDG), `ssl=on`, `scram-sha-256`, `pg_hba` 는 `hostssl arg arg_app <K3s 노드>/32` 만 | 나머지 원격 접속은 `reject` |

절차(EC2 호환 API, 1절):

1. `CreateKeyPair`(개인키는 받은 즉시 `~/.arg/zadara/` 0600 저장, 재조회 불가) → `CreateSecurityGroup` + `AuthorizeSecurityGroupIngress`(위 표).
2. `RunInstances`(`BlockDeviceMapping.1` 로 루트 10 GiB). ⚠ 같은 호출의 두 번째 `BlockDeviceMapping` 은 무시됐다 → 데이터 볼륨은 `CreateVolume` + `AttachVolume` 으로 따로 붙인다.
3. **기존 SG egress 도 연다**(함정 1과 같은 원리): bastion SG egress 22 → DB VM, K3s 노드 SG egress 5432 → DB VM. K3s 노드 egress 는 허용 목록 방식이라 빠뜨리면 API 가 DB 에 못 붙는다.
4. 임시 EIP(`AllocateAddress`/`AssociateAddress`)로 패키지 설치. 이 VPC 는 IPv6 경로가 막혀 있어 apt 가 IPv6 로 붙다 실패하므로 `Acquire::ForceIPv4 "true";` 를 둔다. PostgreSQL 17 은 PGDG 저장소(`/usr/share/postgresql-common/pgdg/apt.postgresql.org.sh`)로 설치.
5. 앱 계정·DB: `CREATE ROLE arg_app LOGIN PASSWORD ...; CREATE DATABASE arg OWNER arg_app;` (비밀번호는 VM 안에서 생성, root 0600 파일).
6. 설치가 끝나면 EIP 를 `DisassociateAddress` + `ReleaseAddress`, journald 크기 제한, `snap refresh --hold`.
7. 클러스터 안에서 접속 시험: `postgres:17` 일회성 파드에서 Secret 의 URL 로 `psql`(psql 은 `+psycopg` 드라이버 접미사를 모르므로 bash 로 `${URL/+psycopg/}` 처럼 떼고 쓴다) → `pg_stat_ssl.ssl = t` 확인.

### 6.3 번들 DB → DB VM 전환 (1회, 2026-11-12 실행)

데이터를 잃지 않도록 API 만 잠시 멈추고 옮긴다(실측 중단 약 1분).

```sh
# 0) 기존 PV 보호: 회수 정책 Delete → Retain (PVC 를 지워도 데이터 유지)
kubectl patch pv <data-arg-postgres-0 의 PV> -p '{"spec":{"persistentVolumeReclaimPolicy":"Retain"}}'
# 1) 쓰기 중단
kubectl -n arg-data scale deploy/arg-api --replicas=0
# 2) 덤프 → DB VM 복원(소유자는 arg_app)
kubectl -n arg-data exec arg-postgres-0 -- sh -c 'pg_dump -U "$POSTGRES_USER" -d arg -Fc' > cutover.dump
#    (DB VM) sudo -u postgres pg_restore --no-owner --role=arg_app --exit-on-error -d arg cutover.dump
# 3) 테이블별 정확한 행 수를 양쪽에서 비교(같아야 진행)
# 4) 전환: Secret 이름을 바꿔 helm 이 arg-db(차트 소유)를 지울 때 영향받지 않게 한다
helm upgrade arg deploy/helm/arg -n arg-data --reuse-values \
  --set localPostgres.enabled=false \
  --set api.secrets.databaseUrl.name=arg-db-external \
  --set backup.databaseUrlSecret.name=arg-db-external --set api.replicas=1 --wait
```

- helm 은 `arg-postgres` StatefulSet·Service·`arg-db` Secret 을 지우지만 StatefulSet 의 PVC 는 남는다. 안정화 확인 전까지 PVC·PV 를 지우지 않는다.
- 덤프 파일(`cutover.dump`)은 전체 데이터다. 안정화 확인 후 운영자 PC·DB VM 에서 지운다.
- 되돌리기: `helm rollback` 으로 직전 리비전에 돌아가면 StatefulSet 이 같은 PVC 로 다시 뜬다(전환 이후 새 DB 에 쓰인 데이터는 반영되지 않는다).

### 6.4 백업

- DB VM 데이터 볼륨 스냅샷(`CreateSnapshot`) — 전환 직후 1회 생성. 주기 스냅샷은 아직 수동이다.
- 차트 `backup` CronJob(`pg_dump`)이 `arg-db-external` 로 DB VM 을 덤프해 K3s 노드 PVC 에 저장한다. DB 와 다른 호스트지만 같은 계정·같은 장애영역이다.

### ⚠ 함정 4 — 3 GiB 루트 디스크가 자동 업데이트로 가득 참

순정 Ubuntu 이미지 루트(약 2.8 GiB)는 apt 목록·캐시, journal, snap(lxd), 그리고 `unattended-upgrades` 가 새 커널을 받을 때 같이 오는 **커널 헤더**(버전마다 약 140 MiB)만으로 100% 가 된다. K3s 데이터가 별도 볼륨(`/var/lib/rancher`)에 있어도 kubelet 은 루트(nodefs) 기준으로 `DiskPressure` 를 판정해 모든 파드를 쫓아낸다.
- 2026-10-31: 약 12일 중단(apt·journal·snap).
- 2026-11-13: 약 47시간 중단. 정리로 84% 까지 내렸지만 다음 날 커널 5.15.0-203 자동 설치가 남은 공간을 다 쓰고 설치 도중 멈췄다.

대책(둘 다 한다):
1. **루트를 10 GiB 이상으로.** 새 VM 은 처음부터, 기존 VM 은 **무중단으로** 늘린다 — 스냅샷 → `ModifyVolume VolumeId=<루트> Size=10`(zCompute EC2 호환 API, 실행 중 적용됨) → VM 안에서 `growpart /dev/vda 1 && resize2fs /dev/vda1`.
2. **[host-hygiene.sh](../../deploy/providers/zadara/host-hygiene.sh)** 를 VM 마다(노드·DB VM·bastion) 한 번 돌린다(멱등, `sudo bash host-hygiene.sh`, 결과 `HOST_HYGIENE_OK`). 루트 확장 반영, journald 50M, apt 자동 정리·옛 커널 자동 제거, DKMS 가 없으면 커널 헤더 제거(커널 이미지 갱신은 유지), 루트가 8 GiB 미만이면 커널 자동 갱신 차단, 쓰지 않는 lxd snap 제거. needrestart 는 목록만(k3s·postgres 를 재시작하지 않음). 인터넷 egress 가 없는 bastion 은 내려받는 단계를 건너뛴다.
- 새 커널은 다음 재부팅 때 적용된다(자동 재부팅 없음).
- 이 VM 에서 `lxc` 를 실행하지 않는다 — lxd snap 이 없으면 `lxd-installer` 가 그 자리에서 lxd 를 설치한다.

### ⚠ 함정 5 — `crictl rmi --prune` 이 평가 이미지를 지운다

레지스트리 없는 배포에서는 노드의 containerd 가 이미지의 유일한 사본이다. `arg-eval-runner` 는 평가할 때만 Job 으로 뜨므로 평소엔 쓰는 파드가 없고, `crictl rmi --prune` 은 이것을 "안 쓰는 이미지"로 지운다. 그 뒤 평가 Job 은 `ErrImageNeverPull`/pull 실패로 멈춘다(2026-11-15 실제로 지웠다가 다시 넣었다). `crictl rmi <이름:태그>` 도 위험하다 — 같은 이미지 ID 를 가진 다른 태그까지 지운다(web 은 코드가 안 바뀌면 태그마다 ID 가 같아, 옛 태그를 지우다 현재 web 이미지가 사라졌다). 옛 태그는 **이름 기록만 지우는** `sudo k3s ctr -n k8s.io images rm docker.io/library/arg-web:<옛 태그>` 로 지운다(내용은 다른 태그가 참조하면 남는다). 이미지는 `/var/lib/rancher` 볼륨에 있어 루트 공간과는 무관하다. 지운 뒤 `kubectl rollout restart` 로 api·web 이미지를, `sudo k3s crictl images | grep arg-eval-runner` 로 평소 파드가 없는 평가 이미지를 확인한다.

## 7. 검증

```sh
kubectl -n arg-data port-forward svc/arg-api 18000:8000
# /healthz → {"status":"ok"}, /readyz → {"database":true,...}
set -a; . scripts/secrets/tokens.env; set +a
python3 scripts/e2e.py --api http://127.0.0.1:18000   # 38/38 통과 기대(결정 흐름 + 검토 큐·점수 척도; Zadara 공개 URL 측정 2026-12-10, main 98aec25)
```

**외부(공개 URL)에서 확인할 때**: `/healthz`·`/readyz` 는 Ingress 가 API 로 보내지 않는다 — `https://<host>/readyz` 는 웹 SPA 의 `index.html` 이 200 으로 답하므로 **API·DB 상태가 아니다**. `/readyz` 는 요청마다 모델 게이트웨이를 호출해(3초 시간 제한) 공개하지 않는다. 외부에서는 `/v1`·`/auth` 를 쓴다:
- 로그인 `POST /auth/login` 200, 또는 API 키로 `GET /v1/projects` 200(Ingress → API → DB 까지 지난다). 감시용으로는 프로젝트 멤버십이 없는 전용 키를 쓴다(아무 프로젝트도 보이지 않는다).
- `scripts/e2e.py --api https://<host>` 도 공개 URL 로 돈다. evaluator·viewer 토큰이 없으면 관리자가 `POST /v1/keys`(`subject` 지정, `expires_in_days: 1`)로 임시 키를 만들고 끝나면 `POST /v1/keys/<id>/revoke`. 시험 프로젝트는 지울 API 가 없어 DB 에서 `delete from projects where slug=...`(FK CASCADE, 감사 로그는 남음).

### 7.1 웹에서 클러스터 평가 돌리기 (2026-11-15 실측)

1. 모델 키 Secret(값은 표준 입력으로만, 셸 기록·인자에 남기지 않는다): `kubectl -n arg-eval apply -f -` 로 `arg-eval-model-key`(키 `key`).
2. 게이트웨이 주소: `helm upgrade … --set api.upstream.litellmBaseUrl=<OpenAI 호환 주소>`(예: `https://api.upstage.ai`). 평가 Job 의 공인 443 egress 는 NetworkPolicy 가 이미 허용한다.
3. Job 토큰 주체(`arg-eval-job-token`, 운영에서는 `alice`)를 프로젝트의 evaluator 로 넣는다.
4. 데이터셋은 외부 `source_uri` 없이 아이템으로 올려도 된다(`PUT …/datasets/{id}/items/{key}`, `meta.position` 으로 순서). Job 이 `export.jsonl` 을 읽고 지문을 확인한다.
5. 웹 '실행' 탭 → '새 실행'. 기본 판정은 없음이라 판정이 있는 결과와 비교하려면 판정 모델을 같은 값으로 준다.

- `/readyz` 의 `model_gateway.healthy` 는 LiteLLM 이 아닌 게이트웨이(Upstage 등)에서 `false` 일 수 있다(`/health/liveliness` 없음). 준비 상태는 DB 로만 판단한다.
- 검증 기록: [validation-real-data-2026-11-15.md](../validation-real-data-2026-11-15.md).

## 8. 웹 UI 공개 — HTTPS (Traefik Ingress + nip.io + Let's Encrypt)

웹(`/`)과 API(`/v1`, `/auth`, `/docs`)가 **단일 host 로 same-origin** 서빙되어 CORS 가 필요 없다. 2026-11-12 부터 HTTPS 로만 서비스한다.

**왜 Let's Encrypt 인가**: Zadara 는 인증서를 발급하지 않는다(ACM 호환 API 는 `ListCertificates` 만 되고 `RequestCertificate` 는 `InvalidAction`, LBaaS 도 가져온 인증서만 쓴다). 팀 도메인이 없어 `<EIP>.nip.io` 에 HTTP-01 로 발급한다.

1. **cert-manager**(버전 고정): `helm upgrade --install cert-manager jetstack/cert-manager --version v1.21.3 -n cert-manager --create-namespace --set crds.enabled=true`
2. **발급자·미들웨어**: [`deploy/providers/zadara/tls/`](../../deploy/providers/zadara/tls/)
   ```sh
   kubectl apply -f deploy/providers/zadara/tls/cluster-issuers.yaml          # letsencrypt-staging / -prod
   kubectl -n arg-data apply -f deploy/providers/zadara/tls/redirect-https.yaml
   kubectl -n arg-data apply -f deploy/providers/zadara/tls/security-headers.yaml   # HSTS·frameDeny·nosniff·Server 제거
   ```
   처음이면 staging 으로 `Certificate` 를 한 번 발급해 경로를 확인한 뒤(발급 한도 절약) prod 로 간다.
3. **SG**: HTTP-01 검증 서버의 IP 가 정해져 있지 않아 **80 은 `0.0.0.0/0`** 이어야 한다(80 은 HTTPS 301 과 검증 경로만 응답). 443 은 검증단 접속을 위해 공개(2026-11-12). 공개 전에 노출됐던 admin 비밀번호를 교체했다.
4. **web 이미지**: 2026-12-24 이후 이미지는 기본값(`/`)으로 웹과 같은 주소의 API 를 부르므로 주소별로 다시 빌드하지 않아도 된다. 주소를 고정하려면 `VITE_ARG_API_URL` 을 준다(http 로 두면 https 페이지가 http API 를 불러 브라우저가 막는다).
   ```sh
   docker buildx build --platform linux/amd64 -f deploy/docker/Dockerfile.web \
     --build-arg VITE_ARG_API_URL=https://<EIP>.nip.io -t arg-web:<sha>-https --load .
   ```
5. **helm**: `values.yaml` 이 `ingress.tlsSecretName=arg-tls`, cert-manager·Traefik 미들웨어 annotation, `insecureCookies=false`, `networkPolicy.allowAcmeHttp01=true` 를 담는다. 설치 시 `--set ingress.enabled=true --set ingress.host=<EIP>.nip.io --set api.publicOrigin=https://<EIP>.nip.io`.
   - ⚠ NetworkPolicy default-deny 아래에서는 cert-manager 검증 파드에 Traefik 이 닿지 못해 **502** 로 검증이 멈춘다. `allowAcmeHttp01` 이 kube-system → solver 8089 만 허용한다.

6. **실제 클라이언트 IP**: K3s ServiceLB 기본(`externalTrafficPolicy=Cluster`)은 출발지를 CNI 게이트웨이(`10.42.0.1`)로 바꾼다. 그대로면 API 가 모든 사용자를 한 IP 로 보아, **같은 계정은 실패 10번, 모든 계정은 실패 50번이면 전원이 5분간 잠긴다**(2026-11-12 `admin` 계정에서 실제 발생). [`traefik-client-ip.yaml`](../../deploy/providers/zadara/traefik-client-ip.yaml)(`Local`) + `api.trustedProxies=10.42.0.0/16` 으로 해결. 확인: 실패 로그인의 감사 기록 IP 가 실제 공인 IP, **외부 클라이언트**가 위조한 `X-Forwarded-For` 는 무시됨(uvicorn 0.54 는 오른쪽부터 신뢰 프록시를 건너뛴다).
   - 수용한 위험: 신뢰 대역(파드 CIDR) 안의 파드(예: 평가 Job)는 XFF 를 위조해 잠금을 우회하거나 남의 IP 를 잠글 수 있다. flannel 단일 노드에서는 Traefik 파드만 따로 좁힐 방법이 없다. API 는 IP 형식이 아닌 값을 한 버킷(`invalid`)으로 세어 키·감사 기록이 불어나지 않게 한다.
7. **CSP 등 웹 보안 헤더**는 웹 이미지 nginx 가 보낸다(Swagger `/docs` 는 API 가 서빙하므로 영향 없음). `connect-src` 에는 빌드 인자 `VITE_ARG_API_URL` 의 origin 이 자동으로 들어간다(웹·API 가 다른 출처인 try_it·로컬도 동작). 실제 브라우저로 로그인·대시보드·비교·사용량·관측을 열어 CSP 위반 0건을 확인했다.

**검증(2026-11-12)**: 인증서 `CN=<EIP>.nip.io`, 발급자 Let's Encrypt, 시스템 신뢰 저장소로 검증 통과, http→https 301, 로그인 쿠키 `__Host-arg_session`(Secure·HttpOnly·SameSite), API·관측 200, `arg web-check` **PASS**. 갱신은 cert-manager 가 만료 30일 전에 자동으로 한다.

- 사람은 자체 세션 로그인(#83), CI·머신은 API 키(Bearer). 관리자 비밀번호는 `.env`(git 제외)와 `arg-admin-bootstrap` Secret 에만 둔다.
- E2E: `python3 scripts/e2e.py --api https://<EIP>.nip.io`.

> ⚠ `nip.io` 는 외부 공유 DNS 이고 Let's Encrypt 발급 한도도 공유될 수 있다. 팀 도메인이 생기면 DNS-01 로 바꾸고 80 을 다시 닫는다. EIP 가 바뀌면 host·인증서·web 이미지를 함께 바꿔야 한다.

## PostgreSQL 접속 (개발용)

DB VM 은 공개 IP 가 없고 5432 는 K3s 노드에서만 받는다. 운영자는 bastion 을 거쳐 DB VM 에 SSH 로 들어가 로컬 소켓으로 접속한다.

```sh
ssh -J ubuntu@<bastion>:443 -i ~/.arg/zadara/<db key> ubuntu@<DB VM private IP>
sudo -u postgres psql -d arg -c "SELECT current_database(), version();"
```

연결 문자열(앱 계정)은 Kubernetes Secret `arg-data/arg-db-external` 과 DB VM 의 root 0600 파일에만 둔다. Secret 값을 출력하지 않는다.

## 운영상 미완료 (Zadara 환경 기준)

- 단일 DB VM·단일 K3s 노드 → **비HA**. DB 는 K3s 와 분리됐지만 각 VM 장애 시 자동 복구는 없다.
- 백업: DB VM 볼륨 스냅샷(수동) + `pg_dump` CronJob(K3s 노드 PVC). 다른 계정·장애영역의 백업 target 과 복구 rehearsal 상시화는 미구성.
- PostgreSQL TLS 는 `sslmode=require`(암호화, 서버 인증서 미검증 — 자체 서명 인증서). `verify-full` 은 차트의 CA 마운트 미지원으로 보류. 외부 Secret Manager 미연동.
- k3s SG: 443 공개(HTTPS, 검증단 접속), 80 공개(HTTP-01 검증·301 전용). 6443/22 는 bastion 에서만.
- 멀티아키 이미지·레지스트리 push 경로·재배포 자동화는 #37/#38/#39/#41에서 다룬다.

제한된 개발/검증용 배포 경로이며 production-ready를 의미하지 않는다.

## 배포 기준과 상태 기록 (2026-12-24 README 에서 옮김)

로컬 개발과 클라우드 배포는 모두 Kubernetes를 대상으로 합니다. 로컬 Kubernetes 클러스터의 설치·관리는 개발자가 담당하고, ARG 배포물은 기존 클러스터에 같은 OCI 이미지와 Kubernetes 배포 계약을 적용하는 방향입니다. Docker Compose와 Terraform은 배포 기준에서 제외합니다.

목표 배포 흐름은 `source → CI/릴리스 게이트 → 이미지 레지스트리 → Kubernetes`입니다. 레지스트리는 provider 선택 사항이며(Zadara 경로에서는 GHCR, AWS는 ECR, GCP는 Artifact Registry), Local 개발 cluster와 클라우드 K3s/K8s에 같은 검증 digest를 배포합니다. 특정 클라우드 서비스를 필수로 두지 않습니다. 레지스트리 중립 원칙은 [core 런북](../runbook.md), provider별 절차는 [provider 가이드](README.md)를 참고하세요.

첫 클라우드 인프라 제공자는 Zadara이며, **단일 노드 K3s에 ARG를 실제 배포하고 공개 HTTPS URL로 E2E 38/38을 검증**했습니다(2026-12-10, main `98aec25`, Helm rev 52, DB `sslmode=verify-full`; 같은 커밋 계열 `2a6c94a`로 로컬 OrbStack K8s 별도 namespace에서도 38/38)(helm install → `/readyz` database:true → E2E; [providers/zadara.md](zadara.md)). 단일 노드 비HA 개발·검증용 baseline이며 제품 운영 지원이나 고가용성을 의미하지 않습니다. Helm 차트(`deploy/helm/arg`)와 provider 가이드가 저장소에 있습니다. AWS/GCP는 미검증 템플릿([providers/](README.md))으로, 같은 core 런북을 각 클라우드에서 밟으면 됩니다.

운영자 접속은 provider별로 다릅니다. Zadara 경로는 별도 bastion VM(SSH TCP 443, 승인된 운영자 `/32`만; K3s API 6443은 bastion 사설 IP에서만)을 거쳐 kubectl·PostgreSQL port-forward를 확인했습니다. 실제 주소와 로컬 전용 key 위치는 비공개 인프라 현황 시트의 `접속 정보` 탭에서 관리합니다. provider별 절차는 [provider 가이드](README.md)를 참고하세요.

### 데이터와 보안 상태

Zadara 배포의 PostgreSQL은 K3s 밖의 **DB 전용 VM**(같은 VPC 사설 IP, 공개 IP 없음)에 있습니다. Zadara에는 관리형 PostgreSQL이 없어 VM을 쓰며, 다른 클라우드는 관리형 DB를 우선합니다. 5432는 K3s 노드에서 오는 TLS(`hostssl`) 연결만 받고, 클라이언트는 전용 CA로 서버 인증서를 검증합니다(`sslmode=verify-full`, 2026-12-10). 앱 계정 `arg_app`의 연결 문자열은 Kubernetes Secret `arg-data/arg-db-external`에 있고, K3s Secret encryption을 활성화했습니다. 실제 비밀값은 Git과 공개 문서에 포함하지 않습니다([providers/zadara.md](zadara.md) 6절).

이번 baseline에는 별도 외부 Secret Manager를 연동하지 않았습니다. 런타임 자격 증명은 K3s가 암호화하는 Kubernetes Secret으로 관리하며, 고객 관리형 암호화 키나 provider key custody는 확인되지 않았습니다.

Zadara native built-in `gp2` Volume Type 설정은 encryption을 활성으로 보고합니다. zCompute EC2-compatible per-volume `Encrypted` 필드는 `false`로 반환되어 서로 일치하지 않으며, provider-managed key의 custody/고객별 키 통제 여부는 확인되지 않았습니다. 이를 고객 관리형 키 암호화로 표현하지 않습니다. PostgreSQL은 단일 인스턴스이며 HA는 없습니다. 백업은 DB VM 볼륨 스냅샷(수동), `pg_dump` CronJob(K3s 노드 PVC), 운영자가 클라우드 밖으로 복사하는 노드 밖 사본(`deploy/db/offnode-pull.sh`, 자동 주기 아님)입니다. 덤프에서 새 DB로 복구하는 리허설은 2026-12-10에 1회 했습니다(복원 1.95초). 절차와 한계는 [docs/db-protection.md](../db-protection.md)를 보세요.

Zadara Kubernetes 파드에서 Upstage `solar-mini4` Chat Completions API 호출이 HTTP 200을 반환했습니다. API key는 `arg-system/upstage-api-key` Kubernetes Secret에 넣었고 테스트 응답 내용은 로그에 남기지 않았습니다. 이는 Zadara에서 외부 모델 API 연결이 되는 smoke 결과이며, 아직 ARG API에 모델 adapter가 통합된 것은 아닙니다.

### 접속 안내

실제 접속 절차와 점검 방법은 provider 가이드([providers/zadara.md](zadara.md))에 정리했습니다. 접속 주소와 승인된 자격증명은 내부 인프라 현황 시트의 `접속 정보` 탭에서 관리하고, 공개 Git에는 비밀값을 올리지 않습니다.

## 관련 자료

- [core 런북](../runbook.md), [인프라 설계](../infra-design.md), [provider 가이드 개요](README.md)
- 내부 접속 주소·작업 상태: Google Sheet **인프라 현황 → 접속 정보** 탭
