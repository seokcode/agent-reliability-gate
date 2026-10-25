# ARG — Agent Reliability Gate

ARG는 네 영역으로 구성되는 오픈소스 제품입니다: **ARG Web**, **ARG API**, **ARG DB**, **Monitoring**.

- **ARG Web**: 자체 프런트엔드입니다. 브라우저는 ARG API만 호출합니다.
- **ARG API**: 인증/RBAC, 평가 orchestration, 비교와 release decision을 담당합니다. LiteLLM·Langfuse에서 필요한 기능은 SDK/API adapter로 사용합니다. DeepEval은 필수 CI release gate이고, 요청 시 Kubernetes Job으로도 실행합니다.
- **ARG DB**: ARG 소유 PostgreSQL이 기본 데이터 저장소입니다. LiteLLM Proxy와 Langfuse 전체 서버를 선택 설치할 때만 각 upstream 전용 저장소를 추가합니다.
- **Monitoring**: ARG는 표준 metrics/logs/traces를 내보냅니다. 고객의 기존 관측 시스템 연결을 우선하며, Grafana 기반 관측 구성은 선택 프로파일입니다. Grafana는 운영자용 UI이며 ARG Web을 대체하지 않습니다.

## Kubernetes 배포 기준

로컬 개발과 클라우드 배포는 모두 Kubernetes를 대상으로 합니다. 로컬 Kubernetes 클러스터의 설치·관리는 개발자가 담당하고, ARG 배포물은 기존 클러스터에 같은 OCI 이미지와 Kubernetes 배포 계약을 적용하는 방향입니다. Docker Compose와 Terraform은 배포 기준에서 제외합니다.

목표 배포 흐름은 `source → CI/필수 DeepEval gate → GHCR → Kubernetes`입니다. GHCR을 기본 OCI 이미지 registry로 정하고, Local 개발 cluster와 Zadara K3s에 같은 검증 digest를 배포합니다. AWS의 ECR/EKS와 비슷한 registry→Kubernetes 흐름을 제공하되 AWS 서비스를 필수로 두지 않습니다. 게시 절차는 [GHCR 이미지 게시 가이드](docs/ghcr-publishing.md)를 참고하세요.

첫 클라우드 인프라 제공자는 Zadara입니다. 현재 Zadara zCompute의 Ubuntu 22.04 단일 노드에 K3s `v1.35.9+k3s1`와 ARG PostgreSQL 17.11을 배포했습니다. 전용 80 GiB block volume을 K3s `local-path` 저장소로 사용하고, PostgreSQL에는 30 GiB PVC를 연결했습니다. 이는 단일 노드 비HA 개발·검증용 baseline이며 제품 운영 지원이나 고가용성을 의미하지 않습니다. ARG Web/API, 제품 schema/migration, Helm chart, 제품 이미지, DeepEval release gate는 아직 구현되지 않았습니다. AWS/GCP는 이후 Kubernetes provider adapter 대상으로 둡니다.

운영자 접속용 Zadara bastion은 별도 VM으로 구성했습니다. SSH는 승인된 운영자 `/32`에서 TCP 443만 허용하고, K3s API TCP 6443은 bastion 사설 IP에서만 허용합니다. bastion을 경유한 kubectl 접근과 PostgreSQL port-forward를 확인했습니다. 실제 주소와 로컬 전용 key 위치는 비공개 인프라 현황 시트에서 관리합니다.

## 데이터와 보안 상태

PostgreSQL Service는 `arg-data` namespace의 `arg-postgres` ClusterIP이며 외부 포트는 공개하지 않습니다. `arg_app` 계정과 URL은 Kubernetes Secret `arg-data/arg-db-credentials`에 저장되고, K3s Secret encryption을 활성화했습니다. DB 접속은 ARG namespace NetworkPolicy와 Bastion 경유 Kubernetes port-forward로 제한합니다. 개발자용 로컬 URL은 비공개 `.arg/zadara/developer-db.env`에 권한 `0600`으로 저장하며 Git·Google Sheet·Drive에 비밀번호를 올리지 않습니다. 연결 절차는 인프라 현황 시트와 운영 안내에서 확인합니다.

이번 baseline에는 별도 외부 Secret Manager를 연동하지 않았습니다. 런타임 자격 증명은 K3s가 암호화하는 Kubernetes Secret으로 관리하며, 고객 관리형 암호화 키나 provider key custody는 확인되지 않았습니다.

Zadara native built-in `gp2` Volume Type 설정은 encryption을 활성으로 보고합니다. zCompute EC2-compatible per-volume `Encrypted` 필드는 `false`로 반환되어 서로 일치하지 않으며, provider-managed key의 custody/고객별 키 통제 여부는 확인되지 않았습니다. 이를 고객 관리형 키 암호화로 표현하지 않습니다. PostgreSQL은 단일 인스턴스이며 HA, 자동 백업, 별도 장애영역 복구와 restore rehearsal는 아직 구성·검증하지 않았습니다. PostgreSQL client TLS도 미설정이며, 현재는 비공개 VPC·ClusterIP·NetworkPolicy 경계와 개발자 port-forward를 사용합니다.

Zadara Kubernetes 파드에서 Upstage `solar-mini4` Chat Completions API 호출이 HTTP 200을 반환했습니다. API key는 `arg-system/upstage-api-key` Kubernetes Secret에 넣었고 테스트 응답 내용은 로그에 남기지 않았습니다. 이는 Zadara에서 외부 모델 API 연결이 되는 smoke 결과이며, 아직 ARG API에 모델 adapter가 통합된 것은 아닙니다.

### 개발자 로컬 PostgreSQL 접속

아래 두 port-forward가 실행 중일 때만 로컬 접속이 됩니다. `<BASTION_PUBLIC_IP>`와 `<K3S_NODE_PRIVATE_IP>`는 비공개 인프라 현황 시트 값을 사용합니다.

```sh
# Terminal 1: bastion을 통해 K3s API 터널 열기
ssh -p 443 -i .arg/zadara/arg-bastion-operator-20261025 \
  -o UserKnownHostsFile=.arg/zadara/bastion_known_hosts \
  -o StrictHostKeyChecking=yes \
  -N -L 16443:<K3S_NODE_PRIVATE_IP>:6443 \
  ubuntu@<BASTION_PUBLIC_IP>

# Terminal 2: DB Service를 로컬 loopback에만 전달
.arg/bin/kubectl-1.35.9 \
  --kubeconfig .arg/zadara/managed-kubeconfig \
  -n arg-data port-forward --address 127.0.0.1 \
  svc/arg-postgres 25432:5432

# Terminal 3: 로컬 전용 자격 증명을 읽고 접속
set -a
source .arg/zadara/developer-db.env
set +a
psql "$DATABASE_URL"
```

`.arg/zadara/developer-db.env`는 로컬 권한 `0600` 파일이며 Git에서 제외됩니다. 비밀번호는 이 파일과 Kubernetes Secret에서만 가져오고 Google Sheet·Drive·GitHub에는 기록하지 않습니다.

## 현재 저장소 상태

저장소에는 이 README, [제품 구현 계획](arg-product-impl-plan-1025.md), [GHCR 이미지 게시 가이드](docs/ghcr-publishing.md)만 추적됩니다. 제품 코드, DB migration, 제품 이미지와 Kubernetes 배포 차트, installer, 승인된 실제 ARG 평가 데이터는 아직 없습니다. Zadara K3s·PostgreSQL·Solar 연결은 인프라 preview이며, Local 및 Zadara의 ARG 제품 배포 profile은 `Planned`입니다. 현재 PostgreSQL image는 서명과 digest를 검증했지만 linux/amd64 Docker Scout 검사에서 3건의 High CVE가 확인됐고, Debian Trixie에 수정 패키지가 없는 상태였습니다. 제품 공개 전 재검사와 해결 여부 판단이 필요합니다.

ARG는 상업적 사용을 허용하는 오픈소스로 공개할 계획입니다. Apache-2.0은 제안안이며 최종 라이선스와 권리 확인은 끝나지 않았습니다. LiteLLM, Langfuse, DeepEval 및 선택형 관측 구성요소의 라이선스는 각 배포물의 고정 버전 기준으로 별도 확인해야 합니다.

## 계획

[ARG 제품 구현 계획](arg-product-impl-plan-1025.md)에서 기능 경계, Kubernetes 배포 순서, 검증 기준과 현재 인프라 상태를 확인할 수 있습니다.
