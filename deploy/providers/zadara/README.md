# Zadara zCompute (✅ 단일 노드 검증)

- 구성: VM 위 단일 노드 K3s + 같은 VPC 의 **DB 전용 VM**(PostgreSQL 17, 사설 IP, TLS). Zadara 에는 관리형 PostgreSQL 이 없다(2026-11-12 확인).
- 값: [values.yaml](values.yaml) — 외부 DB Secret `arg-db-external`, 태그 이미지(레지스트리 없는 import), Traefik Ingress + HTTPS.
- HTTPS: [tls/](tls/) — Let's Encrypt 발급자, HTTP→HTTPS 리다이렉트, 보안 헤더(Zadara 는 인증서를 발급하지 않는다).
- 이미지 전달: [../../registryless/](../../registryless/) (`push-images.sh`, `redeploy.sh`).
- VM 디스크 관리: [host-hygiene.sh](host-hygiene.sh) — 노드·DB VM·bastion 마다 한 번(루트 10 GiB 이상 전제). 루트가 차면 kubelet 이 모든 파드를 쫓아낸다.
- 절차·함정·전환 기록: [docs/cloud/zadara.md](../../../docs/cloud/zadara.md) (6절 DB, 함정 1~5).

```sh
helm upgrade --install arg deploy/helm/arg -n arg-data -f deploy/providers/zadara/values.yaml \
  --set image.api.tag=<sha> --set image.web.tag=<sha> --set image.eval.tag=<sha> \
  --set ingress.enabled=true --set ingress.host=<EIP>.nip.io \
  --set api.publicOrigin=https://<EIP>.nip.io \
  --set networkPolicy.kubeApiCidr=<노드 IP>/32 --set networkPolicy.externalDb.cidr=<DB VM IP>/32
```
