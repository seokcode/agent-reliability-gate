# GCP (📝 템플릿, 미검증)

- 구성(예정): GKE 또는 GCE 위 K3s + **Cloud SQL for PostgreSQL 17**(최소 사양: shared-core, 10 GiB SSD, 단일 영역, 자동 백업, 삭제 보호, 사설 IP).
- 값: [values.yaml](values.yaml) — 외부 DB Secret `arg-db-external`, digest 고정 이미지, NetworkPolicy 켬.
- 가이드 초안: [docs/cloud/gcp.md](../../../docs/cloud/gcp.md). 실제로 밟아 검증한 뒤 상태를 바꾼다.
- 비용은 [Google Cloud Pricing Calculator](https://cloud.google.com/products/calculator)로 확인한다.

## 주의 (템플릿을 실제로 쓰기 전에)

- NetworkPolicy 는 CNI 가 집행해야 효과가 있다. GKE 는 Dataplane V2 또는 NetworkPolicy 활성화가 필요하다. 꺼져 있으면 정책이 조용히 무시된다.
- `networkPolicy.ingressNamespace` 는 클러스터 안 Ingress 컨트롤러(Traefik/nginx)를 전제로 한다. GCE Ingress(NEG) 처럼 클라우드 LB 가 파드로 직접 들어오는 방식은 차트에 ipBlock ingress 와 `ingress.annotations` 가 없어 NetworkPolicy 와 함께 쓸 수 없다(미지원).
- `kubeApiCidr`: private 클러스터의 master CIDR(/28).
- 이미지: 기본 repository 는 `ghcr.io/cloudbro4-arg/*` 다. Artifact Registry 를 쓰면 `image.*.repository` 도 바꾼다.
- 백업 PVC: GKE 기본 StorageClass 를 쓰되 필요 시 지정한다.
