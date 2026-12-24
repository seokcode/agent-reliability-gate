# CI 러너: Zadara self-hosted (2026-11-16)

GitHub 호스티드 러너(`ubuntu-latest`)를 쓰지 않는다. 모든 워크플로는 Zadara k3s 의 러너 파드(라벨 `arg-ci`)에서 돈다.

## 구성 (`deploy/ci-runner/runner.yaml`)
- 네임스페이스 `arg-ci`, 러너 1개(`zadara-arg-ci-1`). 작업은 한 번에 하나씩 돈다.
- 러너 컨테이너: `ghcr.io/actions/actions-runner`(gh CLI 는 시작 스크립트가 고정 버전·체크섬 확인 후 PVC 에 설치), uid 1001, 권한 상승 없음, Kubernetes API 토큰 없음, Docker 없음.
- PostgreSQL 17 사이드카(127.0.0.1:5432): `tests.yml` 의 PostgreSQL 시험용. 예전 `services:` 컨테이너를 대신한다.
- 자원 상한: 러너 CPU 1 · 메모리 1.5Gi · 작업 디스크 4Gi, PostgreSQL CPU 0.5 · 384Mi. 운영 API·웹과 같은 노드라 상한을 넘기지 않게 했다.
- 네트워크: 들어오는 연결 없음. 나가는 연결은 인터넷과 클러스터 DNS 만. 클러스터 내부 서비스(`arg-api.arg-data.svc`), DB VM, k8s API 는 막혀 있다(2026-11-16 파드 안에서 확인). PR 평가는 공개 주소 `https://121.78.39.187.nip.io` 로 ARG 서버에 올린다.

## 처음 등록·재등록
```bash
export KUBECONFIG=~/.arg/zadara/k3s-zadara.yaml        # bastion 터널 필요(docs/operations.md)
kubectl apply -f deploy/ci-runner/runner.yaml
TOK=$(gh api -X POST repos/seokcode/agent-reliability-gate/actions/runners/registration-token --jq .token)   # 1시간 유효
kubectl -n arg-ci create secret generic arg-ci-runner-reg --from-literal=token="$TOK"; unset TOK
kubectl -n arg-ci rollout restart deploy/arg-ci-runner
gh api repos/seokcode/agent-reliability-gate/actions/runners --jq '.runners[] | .name + " " + .status'   # online 확인
kubectl -n arg-ci delete secret arg-ci-runner-reg        # 등록 뒤에는 필요 없다(자격 증명은 PVC 에 저장)
```
파드를 다시 띄워도 PVC(`arg-ci-runner-state`)의 자격 증명으로 재등록 없이 붙는다. PVC 를 지우면 위 절차를 다시 한다.

## 바뀐 워크플로
- 모든 `runs-on` 을 `[self-hosted, arg-ci]` 로 바꿨다.
- `tests.yml`: `services: postgres` 를 빼고 사이드카를 쓴다.
- `arg-pr-check.yml`: Trivy 를 `sudo dpkg -i` 대신 `dpkg-deb -x` 로 풀어 쓴다(러너에 sudo 권한 상승이 없다).
- `publish-images.yml`: push 마다 돌지 않고 수동 실행(또는 태그)에서만 돈다. 러너 파드에 Docker 가 없어 GitHub 호스티드 러너를 쓴다. 절차는 [image-supply-chain.md](image-supply-chain.md).

## 보안 전제
- 비공개 저장소이고, fork PR 은 `arg-pr-eval` 이 건너뛴다. 공개 저장소로 바꾸면 fork PR 코드가 이 러너에서 돌 수 있으므로 **공개 전에 러너를 떼거나 fork PR 승인 필수 설정을 켠다.**
- 러너는 운영 노드에서 돈다. 격리는 네임스페이스·네트워크 정책·자원 상한 수준이며 VM 격리는 아니다. 전용 VM 으로 옮기려면 같은 매니페스트를 다른 노드(또는 클러스터)에 적용하면 된다.

## 한계
- 러너 1개라 PR 이 몰리면 줄을 선다(PR 1개당 시험·PR 점검·PR 평가 합쳐 약 10분).
- 노드가 2 vCPU · 3.8GB 라 시험 중에는 운영 API 응답이 느려질 수 있다.
- **운영 파드 재시작 사고(#501):** 2026-12-22 부터 backend 시험 후반마다 k3s `Slow SQL` 이 쌓이고(62·107·555건) API·웹·게이트웨이·DNS 파드가 재시작했다.
  - 원인은 메모리다. FastAPI 의 전역 캐시가 시험마다 만든 앱을 붙잡아 pytest 가 계속 커졌고(로컬 813MB, PostgreSQL 시험 제외), swap 이 없는 노드가 파일 캐시를 버리고 디스크에서 되읽느라 k3s 저장소가 멈췄다. 측정값은 메모리 압박 full 5분 평균 21.7%, IO 압박 full 43%.
  - 처음에는 시험용 PostgreSQL 의 fsync 를 의심해 껐지만 다음 실행에서 555건으로 재발했다. 틀린 진단이었다. 버리는 DB 라 설정은 그대로 둔다.
  - 고침: `tests/api/conftest.py` 가 시험마다 캐시를 비운다(로컬 최고 340MB). `tests/api/test_app_memory.py` 가 재발을 잡는다.
  - 확인(run 51473300287): 같은 시험 전체를 도는 동안 `Slow SQL` 2건, 파드 재시작 0건, 시험 후반 pytest 최고 480MB, 노드 여유 메모리 약 1GB. 한 번의 실행이다. 재발하면 시험 프로세스 메모리부터 본다.
