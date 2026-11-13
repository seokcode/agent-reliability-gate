# Helm 차트 `arg` (Preview — 로컬 검증)

`deploy/helm/arg` 는 ARG Web·API·마이그레이션 hook·평가 Job RBAC·NetworkPolicy·선택 백업을 배포하는 차트다. **PostgreSQL 은 설치하지 않는다**(클러스터 밖 관리형 DB 또는 DB 전용 VM 을 쓴다. 번들 PostgreSQL 은 로컬 체험 전용). 대상별 값은 [deploy/providers/](../providers/README.md). 설계 배경과 한계는 [docs/infra-design.md](../../docs/infra-design.md).

지원 상태 **Preview**: 로컬 k3d 단일 노드에서 `helm install` → 마이그레이션 → API/Web Running → `/readyz` database:true → `scripts/e2e.py` 20/20 을 확인했다. Zadara 단일 노드 K3s(클러스터 밖 DB VM)에서도 설치·운영 중이다([docs/cloud/zadara.md](../../docs/cloud/zadara.md)). AWS/GCP 는 미검증 템플릿이다.

```bash
helm upgrade --install arg deploy/helm/arg -n arg-app -f deploy/providers/zadara/values.yaml \
  --set image.api.digest=sha256:<검증된 digest> --set image.web.digest=sha256:<...> --set image.eval.digest=sha256:<...> \
  --set networkPolicy.kubeApiCidr=<K3s node private IP>/32
```
- 이미지는 **digest 필수**(없으면 렌더링 실패). 로컬 개발만 `deploy/providers/local/values.yaml` 의 `allowTag`.
- 설치 전에 운영자가 만들 것: DB Secret(`api.secrets.databaseUrl` 이 가리키는 이름, 예: `arg-db-external`, 키 `url`), `arg-api-tokens`(키 `tokens.json`), 네임스페이스 `arg-eval` 과 그 안의 Secret `arg-eval-job-token`, 그리고 모델 평가 시 `arg-eval` 네임스페이스의 Secret `arg-eval-model-key`(키 `key`, 모델 게이트웨이 API 키 — 없으면 평가 Job 이 모델 호출에서 401). 값은 Git 에 쓰지 않는다. 점검 목록은 설치 후 NOTES 에 나온다.
- 환경변수 이름은 코드와 같다: `arg/api/settings.py`, `arg/executors.py`, `arg/api/telemetry.py`.
- 백업 CronJob 과 복구 리허설 Job 은 `backup.enabled` / `backup.restoreRehearsal.enabled` 로 켠다(스크립트는 PostgreSQL 17 컨테이너에서 실행해 확인).
- 단일 노드 비HA 전제. Ingress 는 기본 꺼짐이며 `/metrics` 는 노출하지 않는다.

## 로컬 개발 설치 (opt-in PostgreSQL, #14)

운영과 달리 로컬에서는 차트가 **ephemeral PostgreSQL 과 `arg-db` Secret 을 함께 만들어** 외부 DB 없이 원클릭으로 설치된다. `deploy/providers/local/values.yaml` 이 `localPostgres.enabled: true` 를 켠다. 운영/Zadara 는 이 값을 쓰지 않으며 `localPostgres` 는 기본 꺼짐이다('infra owns the DB' 불변식).

```bash
# 로컬 클러스터(k3d/kind/OrbStack)에 이미지 빌드·import 후:
kubectl create ns arg-app; kubectl create ns arg-eval
kubectl -n arg-app create secret generic arg-api-tokens --from-file=tokens.json=scripts/secrets/tokens.json
kubectl -n arg-eval create secret generic arg-eval-job-token --from-literal=token=<평가 Job 토큰>
helm install arg deploy/helm/arg -n arg-app -f deploy/providers/local/values.yaml \
  --set networkPolicy.enabled=false
# arg-db 와 PostgreSQL 은 차트가 자동으로 만든다(수동 생성 불필요).
```
- `arg-db` 를 손으로 만들지 않는다 — 차트가 PostgreSQL StatefulSet(PVC)과 함께 만들고, migrate-job(post-install)의 `wait-for-db` initContainer 가 DB 준비를 기다린다.
- 데이터는 PVC 라 `helm upgrade` 에는 남지만 노드 하나에 묶인다. 클라우드에서는 쓰지 않는다.
- 모델 평가까지 돌리려면 `arg-eval/arg-eval-model-key` Secret 도 만든다(없으면 평가 Job 이 모델 호출 401).

## 클라우드 자동 배포 (CD, self-hosted runner, #33)

클라우드 클러스터(첫 지원 provider: Zadara K3s)는 **GitHub Actions self-hosted runner** 로 자동 배포한다. `publish-images.yml` 의 `deploy` 잡이 담당한다: 빌드·서명(GitHub-hosted)과 분리되어, self-hosted runner 는 **서명 검증 + `helm upgrade` 만** 한다.

```
git tag v* → publish(GitHub-hosted: 빌드·Trivy·cosign·SBOM → GHCR)
          → deploy(self-hosted: cosign verify → helm upgrade --atomic)
```

### 오픈소스가 제공하는 것
- `deploy` 워크플로 잡 + self-hosted 라벨 규약 `arg-deploy`
- digest 고정 배포(태그 아님) + 배포 전 서명 검증
- 이 셋업 가이드

### 클러스터 소유자가 해야 하는 것 (provider 무관)
1. **self-hosted runner 등록** — 클러스터 API 에 닿는 네트워크 위치에 둔다(예: bastion VM). 라벨 `arg-deploy`. 전용 OS 사용자(root/sudo·docker 없이), helm·kubectl·cosign 만 설치. `--ephemeral` 권장.
2. **kubeconfig** — runner 로컬 `~/.kube/config`(mode 600)에만 둔다. **GitHub Secret 에 클러스터 자격증명을 올리지 않는다.** namespace 한정 ServiceAccount 토큰 권장(cluster-admin 금지).
3. **운영자 Secret** — 설치 전 체크리스트(위 "로컬 개발 설치"의 arg-api-tokens, arg-eval-job-token, 모델 평가 시 arg-eval-model-key) 를 대상 네임스페이스에 만든다. DB 는 provider 가 운영하는 PostgreSQL(관리형 또는 DB 전용 VM)의 연결 문자열 Secret(예: `arg-db-external`).
4. **저장소 변수(Settings → Variables)로 활성화** — 기본은 꺼져 있다:
   - `ARG_DEPLOY_ENABLED=true`
   - `ARG_DEPLOY_ENVIRONMENT=<환경 이름>` (GitHub Environment 승인 게이트)
   - `ARG_DEPLOY_VALUES=deploy/providers/<provider>/values.yaml`
   - `ARG_DEPLOY_NAMESPACE=<네임스페이스>`
5. **GitHub Environment 승인자 지정** — 배포 전 수동 승인 게이트.

### 보안 계약
- `deploy` 잡은 tag/수동 실행에서만 트리거된다. 포크 PR 은 self-hosted runner 에서 실행되지 않는다.
- 배포 전 `cosign verify` 로 **이 저장소의 publish 워크플로가 서명한 digest** 만 통과시킨다.
- 실제 클러스터 주소·IP·자격증명은 저장소/이슈/가이드에 넣지 않는다(placeholder·runner 로컬·Secret).
