# AWS (📝 템플릿, 미검증)

- 구성(예정): EKS 또는 EC2 위 K3s + **Amazon RDS for PostgreSQL 17**(최소 사양: `db.t4g.micro`, gp3 20 GiB, Single-AZ, 자동 백업, 삭제 보호).
- 값: [values.yaml](values.yaml) — 외부 DB Secret `arg-db-external`, digest 고정 이미지, NetworkPolicy 켬.
- 가이드 초안: [docs/cloud/aws.md](../../../docs/cloud/aws.md). 실제로 밟아 검증한 뒤 상태를 바꾼다.
- 비용은 [AWS Pricing Calculator](https://calculator.aws/)로 확인한다.

## 주의 (템플릿을 실제로 쓰기 전에)

- NetworkPolicy 는 CNI 가 집행해야 효과가 있다. EKS 는 VPC CNI 의 network policy 기능을 켜야 한다. 꺼져 있으면 정책이 조용히 무시된다.
- `networkPolicy.ingressNamespace` 는 클러스터 안 Ingress 컨트롤러(Traefik/nginx)를 전제로 한다. ALB(target-type ip) 처럼 클라우드 LB 가 파드로 직접 들어오는 방식은 차트에 ipBlock ingress 와 `ingress.annotations` 가 없어 NetworkPolicy 와 함께 쓸 수 없다(미지원).
- `kubeApiCidr`: EKS control-plane ENI 가 있는 서브넷 CIDR(업그레이드 때 IP 가 바뀌므로 /32 금지).
- 이미지: 기본 repository 는 `ghcr.io/cloudbro4-arg/*` 다. ECR 를 쓰면 `image.*.repository` 도 바꾼다.
- 백업 PVC: 기본 StorageClass 가 없는 EKS 버전이 있으니 `backup.persistence.storageClass`(예: gp3)를 지정한다. [미확인: 버전별 기본값]
