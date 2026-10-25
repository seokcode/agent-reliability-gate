# ARG — Agent Reliability Gate

ARG는 네 영역으로 구성되는 오픈소스 제품입니다: **ARG Web**, **ARG API**, **ARG DB**, **Monitoring**.

- **ARG Web**: 자체 프런트엔드입니다. 브라우저는 ARG API만 호출합니다.
- **ARG API**: 인증/RBAC, 평가 orchestration, 비교와 release decision을 담당합니다. LiteLLM·Langfuse에서 필요한 기능은 SDK/API adapter로 사용합니다. DeepEval은 필수 CI release gate이고, 요청 시 Kubernetes Job으로도 실행합니다.
- **ARG DB**: ARG 소유 PostgreSQL이 기본 데이터 저장소입니다. LiteLLM Proxy와 Langfuse 전체 서버를 선택 설치할 때만 각 upstream 전용 저장소를 추가합니다.
- **Monitoring**: ARG는 표준 metrics/logs/traces를 내보냅니다. 고객의 기존 관측 시스템 연결을 우선하며, Grafana 기반 관측 구성은 선택 프로파일입니다. Grafana는 운영자용 UI이며 ARG Web을 대체하지 않습니다.

## Kubernetes 배포 기준

로컬 개발과 클라우드 배포는 모두 Kubernetes를 대상으로 합니다. 로컬 Kubernetes 클러스터의 설치·관리는 개발자가 담당하고, ARG 배포물은 기존 클러스터에 같은 OCI 이미지와 Kubernetes 배포 계약을 적용하는 방향입니다. Docker Compose와 Terraform은 배포 기준에서 제외합니다.

목표 배포 흐름은 `source → CI/필수 DeepEval gate → GHCR → Kubernetes`입니다. GHCR을 기본 OCI 이미지 registry로 정하고, Local 개발 cluster와 Zadara K3s에 같은 검증 digest를 배포합니다. AWS의 ECR/EKS와 비슷한 registry→Kubernetes 흐름을 제공하되 AWS 서비스를 필수로 두지 않습니다. 게시 절차는 [GHCR 이미지 게시 가이드](docs/ghcr-publishing.md)를 참고하세요.

첫 클라우드 인프라 제공자는 Zadara입니다. 현재는 Zadara zCompute에 Ubuntu 22.04 단일 노드와 K3s `v1.35.9+k3s1` 기본 클러스터를 배포하고 확인했습니다. 이는 비HA 개발·검증용 baseline입니다. 이 저장소에는 ARG Web/API, ARG PostgreSQL, 평가 Job, Helm chart, container image가 아직 없으므로 ARG 제품 workload는 배포되지 않았습니다. AWS/GCP는 이후 Kubernetes provider adapter 대상으로 둡니다.

운영자 접속용 Zadara bastion도 별도 VM으로 구성했습니다. SSH는 운영자 단일 `/32`에서 TCP 443으로만 허용하고, K3s API는 bastion 사설 IP에서 오는 TCP 6443만 허용합니다. bastion→K3s API 네트워크 연결은 확인했지만 기존 K3s 노드의 client credential/kubeconfig를 현재 workstation에서 확보하지 못해 kubectl 세션은 아직 확인되지 않았습니다. 환경별 접속 주소와 로컬 전용 SSH key 위치는 인프라 현황 시트에서 관리합니다.

## 데이터와 보안 상태

ARG PostgreSQL은 제품의 기본 구성요소로 클러스터 내부에 배포할 계획입니다. **현재 개발자에게 전달할 ARG 데이터베이스 URL은 없습니다.** 제품 DB와 Secret이 아직 없기 때문입니다. 현재 Zadara 노드의 40 GiB root volume은 제공자 조회상 at-rest encryption이 꺼져 있어 민감한 workload나 DB를 올리지 않습니다. Kubernetes Secret 암호화 설정만으로 디스크 암호화 요건을 대신할 수 없습니다. 암호화된 저장소와 PVC 백업·복구 검증이 선행되어야 합니다.

## 현재 저장소 상태

저장소에는 이 README, [제품 구현 계획](arg-product-impl-plan-1025.md), GHCR 이미지 게시 가이드가 있습니다. 제품 코드, DB migration, 이미지, Kubernetes chart/manifests, installer, 승인된 실제 ARG 평가 데이터는 아직 없습니다. 따라서 Zadara에 배포된 것은 빈 K3s baseline이며, Local 및 Zadara의 ARG 제품 배포는 아직 `Planned`입니다.

ARG는 상업적 사용을 허용하는 오픈소스로 공개할 계획입니다. Apache-2.0은 제안안이며 최종 라이선스와 권리 확인은 끝나지 않았습니다. LiteLLM, Langfuse, DeepEval 및 선택형 관측 구성요소의 라이선스는 각 배포물의 고정 버전 기준으로 별도 확인해야 합니다.

## 계획

[ARG 제품 구현 계획](arg-product-impl-plan-1025.md)에서 기능 경계, Kubernetes 배포 순서, 검증 기준과 현재 인프라 상태를 확인할 수 있습니다.
