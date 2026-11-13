# 로컬 (✅ 검증, 체험 전용)

- 개발자 소유 로컬 Kubernetes(OrbStack, kind, k3d, minikube).
- 값: [values.yaml](values.yaml) — 번들 PostgreSQL(`localPostgres.enabled=true`)을 켜는 **유일한** 값 파일이다. 노드 하나에 데이터가 묶이므로 클라우드에서 쓰지 않는다.
- 절차: [docs/local.md](../../../docs/local.md).

```sh
helm install arg deploy/helm/arg -f deploy/providers/local/values.yaml
```
