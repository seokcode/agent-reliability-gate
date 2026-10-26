# 레지스트리 없는 배포 / 재배포 스크립트

레지스트리 push 권한이 없거나(예: GHCR `write:packages` 부재, #39) 클러스터에 registry egress가 없을 때, 로컬 빌드 이미지를 **노드 containerd에 직접 import**하고 helm으로 배포한다. provider에 종속되지 않는다(노드 주소·bastion·플랫폼을 env로 받음).

관련 이슈: #38(이미지 전달), #41(재배포 자동화), #37(멀티아키/플랫폼 일치).

## 파일
- `push-images.sh` — 빌드 → `docker save` → (bastion 경유) scp → `ctr import --platform` → `crictl` 검증
- `redeploy.sh` — `push-images.sh` + `helm upgrade --install` + `/readyz` rollout 확인. 실패 시 `helm rollback` 안내
- `target.env.example` — 대상 설정 예시(실제 값은 git 밖에 복사해 사용)

## 사용

```sh
# 1) 설정을 git 밖으로 복사해 편집 (노드 IP/키/플랫폼/bastion/네임스페이스)
cp deploy/registryless/target.env.example ~/.arg/zadara/target.env
$EDITOR ~/.arg/zadara/target.env

# 2) 로드 + kubeconfig 지정 후 재배포 (이미지 빌드/전달/import + helm upgrade)
set -a; . ~/.arg/zadara/target.env; set +a
KUBECONFIG=~/.arg/zadara/k3s-zadara.yaml ./deploy/registryless/redeploy.sh

# 이미지만 노드에 넣기(배포 없이):
#   ./deploy/registryless/push-images.sh
# 이미 push 한 뒤 helm 만:
#   ARG_SKIP_PUSH=1 KUBECONFIG=... ./deploy/registryless/redeploy.sh
```

## 안전·전제
- **플랫폼 일치**: 노드 arch와 `ARG_PLATFORM`이 다르면 스크립트가 **빌드 전에 실패**시킨다. arch 불일치 이미지는 CRI가 조용히 무시하고 레지스트리 pull로 폴백하기 때문(#37).
- **태그**: 기본은 git short SHA. `latest`/`dev`를 릴리스 태그로 쓰지 않는다.
- **비밀값**: 스크립트는 토큰/Secret을 만들지 않는다. `arg-api-tokens` 등 Secret은 운영자가 미리 만든다([cloud/zadara.md](../../docs/cloud/zadara.md), [local.md](../../docs/local.md)).
- **롤백**: `helm upgrade` 실패 시 직전 리비전 번호와 `helm rollback` 명령을 출력한다.

정식 레지스트리(GHCR/ECR/Artifact Registry) 경로가 가능하면 그쪽이 우선이다. 이 스크립트는 레지스트리를 못 쓰는 환경의 경로다.
