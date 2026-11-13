# AWS 배포 가이드

> **상태: 📝 템플릿 (미검증).** AWS에서 아직 실제 배포·검증을 하지 않았다. 아래는 AWS에서 다를 것으로 예상되는 점의 초안이며, 실제로 밟아 확인한 뒤 상태를 갱신한다. 검증 전까지 이 문서를 "되는 절차"로 신뢰하지 않는다.

공통 절차는 [core 런북](../runbook.md)을 따른다. 이 문서는 **AWS에서만 다른 점**만 적는다.

## 1. 노드 생성
- EC2 인스턴스(예: `t3.medium` 이상, 2 vCPU / 4 GiB). 또는 관리형 EKS 사용.
- 단일 노드 K3s: core 런북의 K3s 설치를 그대로 적용. EKS면 K3s 설치 단계는 생략하고 kubeconfig만 받는다.

## 2. 네트워크 / 방화벽
- 보안그룹: 관리 포트(22, 6443)는 bastion/허용 IP로 제한. 80/443은 ALB 또는 허용 소스로.
- egress: NAT Gateway 또는 public subnet + IGW. (Zadara와 달리 NAT Gateway가 표준)

## 3. L7 진입점
- **옵션 A (중립 권장):** 클러스터 내 Traefik/nginx Ingress + 노드/NLB로 노출.
- **옵션 B:** ALB + AWS Load Balancer Controller로 Ingress 연결. 벤더 종속이 생기므로 선택적.

## 4. 레지스트리 / 이미지
- ECR 또는 GHCR. ECR이면 `aws ecr get-login-password`로 로그인 후 push.
- 멀티아키(amd64+arm64) 빌드 권장(#37). Graviton(arm64) 노드면 arm64 필수.

## 5. 저장소 / DB
- DB: **Amazon RDS for PostgreSQL 17** 최소 사양(`db.t4g.micro`, gp3 20 GiB, Single-AZ, 자동 백업, 삭제 보호). 클러스터 안 번들 PostgreSQL 은 쓰지 않는다. RDS 보안그룹은 노드/파드 CIDR 의 5432 만 허용.
- EBS 루트 볼륨 크기를 넉넉히(또는 추가 EBS를 `/var/lib/rancher`에).

## 6. 배포 / 검증
- [`deploy/providers/aws/values.yaml`](../../deploy/providers/aws/values.yaml)을 쓰고 이미지 digest·ingress·CIDR 은 `--set` 으로 준다. DB 는 RDS(Secret `arg-db-external`).
- `/readyz`, `scripts/e2e.py` 20/20.

## 특이사항 / 함정
- (검증 시 기록)
