# GCP 배포 가이드

> **상태: 📝 템플릿 (미검증).** GCP에서 아직 실제 배포·검증을 하지 않았다. 아래는 GCP에서 다를 것으로 예상되는 점의 초안이며, 실제로 밟아 확인한 뒤 상태를 갱신한다. 검증 전까지 이 문서를 "되는 절차"로 신뢰하지 않는다.

공통 절차는 [core 런북](../runbook.md)을 따른다. 이 문서는 **GCP에서만 다른 점**만 적는다.

## 1. 노드 생성
- Compute Engine 인스턴스(예: `e2-medium`, 2 vCPU / 4 GiB). 또는 관리형 GKE 사용.
- 단일 노드 K3s: core 런북의 설치 적용. GKE면 K3s 생략, `gcloud container clusters get-credentials`로 kubeconfig.

## 2. 네트워크 / 방화벽
- VPC 방화벽 규칙: 관리 포트(22, 6443)는 bastion/허용 범위로 태그 기반 제한. 80/443은 LB 또는 허용 소스로.
- egress: Cloud NAT로 private 인스턴스의 아웃바운드 확보.

## 3. L7 진입점
- **옵션 A (중립 권장):** 클러스터 내 Traefik/nginx Ingress.
- **옵션 B:** GCE Ingress(외부 HTTP(S) LB) + GKE Ingress 컨트롤러. 벤더 종속이므로 선택적.

## 4. 레지스트리 / 이미지
- Artifact Registry 또는 GHCR. Artifact Registry면 `gcloud auth configure-docker`로 로그인.
- 멀티아키(amd64+arm64) 빌드 권장(#37). Tau T2A(arm64) 노드면 arm64 필수.

## 5. 저장소 / DB
- DB: **Cloud SQL for PostgreSQL 17** 최소 사양(shared-core, 10 GiB SSD, 단일 영역, 자동 백업, 삭제 보호), 사설 IP 연결. 클러스터 안 번들 PostgreSQL 은 쓰지 않는다.
- 부팅 디스크 크기를 넉넉히(또는 추가 영구 디스크를 `/var/lib/rancher`에).

## 6. 배포 / 검증
- [`deploy/providers/gcp/values.yaml`](../../deploy/providers/gcp/values.yaml)을 쓰고 이미지 digest·ingress·CIDR 은 `--set` 으로 준다. DB 는 Cloud SQL(Secret `arg-db-external`, 사설 IP).
- `/readyz`, `scripts/e2e.py` 20/20.

## 특이사항 / 함정
- (검증 시 기록)
