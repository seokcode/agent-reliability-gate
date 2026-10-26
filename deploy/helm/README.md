# Helm 차트 `arg` (Planned)

`deploy/helm/arg` 는 ARG Web·API·마이그레이션 hook·평가 Job RBAC·NetworkPolicy·선택 백업을 배포하는 차트다. **PostgreSQL 은 설치하지 않는다**(인프라가 `arg-data` 에 배포한 것을 쓴다). 설계 배경과 한계는 [docs/infra-design.md](../../docs/infra-design.md).

지원 상태 **Planned**: `helm lint`, `helm template`, `tests/test_helm_chart.py` 로 렌더링 계약만 검증했고 실제 클러스터에 설치한 증거는 없다.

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
