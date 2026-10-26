# Helm 차트 `arg` (Preview — 로컬 검증)

`deploy/helm/arg` 는 ARG Web·API·마이그레이션 hook·평가 Job RBAC·NetworkPolicy·선택 백업을 배포하는 차트다. **PostgreSQL 은 설치하지 않는다**(인프라가 `arg-data` 에 배포한 것을 쓴다). 설계 배경과 한계는 [docs/infra-design.md](../../docs/infra-design.md).

지원 상태 **Preview**: 로컬 k3d 단일 노드에서 `helm install` → 마이그레이션 → API/Web Running → `/readyz` database:true → `scripts/e2e.py` 20/20 을 확인했다. **로컬 한정**이며 Zadara 등 대상 환경 설치는 아직 미검증이다.

```bash
helm upgrade --install arg deploy/helm/arg -n arg-app -f deploy/helm/arg/values-zadara.yaml \
  --set image.api.digest=sha256:<검증된 digest> --set image.web.digest=sha256:<...> --set image.eval.digest=sha256:<...> \
  --set networkPolicy.kubeApiCidr=<K3s node private IP>/32
```
- 이미지는 **digest 필수**(없으면 렌더링 실패). 로컬 개발만 `values-local.yaml` 의 `allowTag`.
- 설치 전에 운영자가 만들 것: Secret `arg-db`(키 `url`), `arg-api-tokens`(키 `tokens.json`), 네임스페이스 `arg-eval` 과 그 안의 Secret `arg-eval-job-token`, 그리고 모델 평가 시 `arg-eval` 네임스페이스의 Secret `arg-eval-model-key`(키 `key`, 모델 게이트웨이 API 키 — 없으면 평가 Job 이 모델 호출에서 401). 값은 Git 에 쓰지 않는다. 점검 목록은 설치 후 NOTES 에 나온다.
- 환경변수 이름은 코드와 같다: `arg/api/settings.py`, `arg/executors.py`, `arg/api/telemetry.py`.
- 백업 CronJob 과 복구 리허설 Job 은 `backup.enabled` / `backup.restoreRehearsal.enabled` 로 켠다(스크립트는 PostgreSQL 17 컨테이너에서 실행해 확인).
- 단일 노드 비HA 전제. Ingress 는 기본 꺼짐이며 `/metrics` 는 노출하지 않는다.

## 로컬 개발 설치 (opt-in PostgreSQL, #14)

운영과 달리 로컬에서는 차트가 **ephemeral PostgreSQL 과 `arg-db` Secret 을 함께 만들어** 외부 DB 없이 원클릭으로 설치된다. `values-local.yaml` 이 `localPostgres.enabled: true` 를 켠다. 운영/Zadara 는 이 값을 쓰지 않으며 `localPostgres` 는 기본 꺼짐이다('infra owns the DB' 불변식).

```bash
# 로컬 클러스터(k3d/kind/OrbStack)에 이미지 빌드·import 후:
kubectl create ns arg-app; kubectl create ns arg-eval
kubectl -n arg-app create secret generic arg-api-tokens --from-file=tokens.json=scripts/secrets/tokens.json
kubectl -n arg-eval create secret generic arg-eval-job-token --from-literal=token=<평가 Job 토큰>
helm install arg deploy/helm/arg -n arg-app -f deploy/helm/arg/values-local.yaml \
  --set networkPolicy.enabled=false
# arg-db 와 PostgreSQL 은 차트가 자동으로 만든다(수동 생성 불필요).
```
- `arg-db` 를 손으로 만들지 않는다 — localPostgres hook 이 pre-install 로 먼저 만들고, migrate-job 의 `wait-for-db` initContainer 가 DB 준비를 기다린다.
- 데이터는 emptyDir(ephemeral)이라 재설치하면 사라진다. 영속성·백업은 로컬 범위 밖.
- 모델 평가까지 돌리려면 `arg-eval/arg-eval-model-key` Secret 도 만든다(없으면 평가 Job 이 모델 호출 401).
