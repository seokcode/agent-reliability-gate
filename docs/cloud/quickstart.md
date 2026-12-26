# 서버 1대에 올리기 (K3s 빠른 설치)

리눅스 서버 1대와 도메인(또는 공인 IP)만 있으면 HTTPS 콘솔까지 뜬다. AWS EC2, GCP VM, Zadara 등 어디서나 같다.

> **확인한 범위(2026-12-26)**: 새 x86_64 Ubuntu 서버(GitHub 호스팅 러너, K3s v1.37.4)에서 아래 1~5절을 게시된 `v0.1.1` 이미지로 실행해 HTTPS 로그인, 비밀번호 변경, API 로 프로젝트 만들기, 4절 다시 실행, 삭제까지 확인했다. 공인 IP 가 없어 인증서는 자체 서명으로 바꿨고 접속은 서버 안에서 했다. Let's Encrypt 발급은 같은 매니페스트로 Zadara 에서 확인했다. AWS·GCP 의 VM 에서 직접 돌려 보지는 않았다.
>
> **체험·검증용이다.** DB 가 같은 서버의 디스크에 있어 서버를 잃으면 데이터도 잃는다. 운영은 외부 DB 를 쓴다([external-db.md](../external-db.md)).

## 준비물
- 리눅스 서버: 2 vCPU · 메모리 4 GB · 디스크 40 GB 이상, **x86_64**(게시 이미지가 amd64 다. arm64 서버는 이미지를 직접 빌드한다: [deployment.md](../deployment.md#이미지-플랫폼-arm64--amd64)).
- 방화벽: 80·443 은 전체에 연다(80 은 인증서 검증과 HTTPS 이동에 쓴다). 22 는 내 IP 만. 6443 은 열지 않는다.
- 주소: 서버를 가리키는 도메인. 없으면 `<공인 IP>.nip.io` 를 쓴다.
- 도구: `git`·`curl`·`openssl`. 최소 설치 이미지에는 `git` 이 없을 수 있다(Ubuntu·Debian: `sudo apt-get update && sudo apt-get install -y git`).

아래 명령은 모두 **서버 안에서** 실행한다.

## 1. K3s·Helm 설치와 저장소 받기
```sh
curl -sfL https://get.k3s.io | sudo sh -s - --write-kubeconfig-mode 600
mkdir -p ~/.kube && sudo cat /etc/rancher/k3s/k3s.yaml > ~/.kube/config && chmod 600 ~/.kube/config
export KUBECONFIG=~/.kube/config
curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash
git clone https://github.com/cloudbro4-arg/agent-reliability-gate.git && cd agent-reliability-gate
export HOST=arg.example.com      # 내 도메인 또는 <공인 IP>.nip.io
```

## 2. HTTPS 인증서 준비
```sh
helm repo add jetstack https://charts.jetstack.io
helm upgrade --install cert-manager jetstack/cert-manager --version v1.21.3 -n cert-manager --create-namespace --set crds.enabled=true --wait
kubectl create namespace arg; kubectl create namespace arg-eval
kubectl apply -f deploy/providers/zadara/tls/cluster-issuers.yaml
kubectl -n arg apply -f deploy/providers/zadara/tls/redirect-https.yaml -f deploy/providers/zadara/tls/security-headers.yaml
kubectl apply -f deploy/providers/zadara/traefik-client-ip.yaml      # 로그인 잠금이 실제 접속 IP 로 동작하게
```

## 3. API 토큰
관리자 토큰(프로젝트 만들기·CI 용)과 평가 작업용 토큰을 만든다. 서버에는 해시만 저장된다.
```sh
ADMIN_TOKEN=arg-$(openssl rand -hex 24); JOB_TOKEN=arg-$(openssl rand -hex 24)
sha() { printf %s "$1" | openssl dgst -sha256 -r | cut -d' ' -f1; }
kubectl -n arg create secret generic arg-api-tokens --from-literal=tokens.json="{\"$(sha $ADMIN_TOKEN)\":{\"subject\":\"root\",\"platform_admin\":true},\"$(sha $JOB_TOKEN)\":{\"subject\":\"arg-eval-job\",\"platform_admin\":false}}"
kubectl -n arg-eval create secret generic arg-eval-job-token --from-literal=token=$JOB_TOKEN
echo "$ADMIN_TOKEN"      # 비밀번호 관리자에 저장한다. 다시 볼 수 없다
```

## 4. ARG 설치
```sh
NODE_IP=$(kubectl get nodes -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')
# DB 비밀번호는 처음 한 번만 만든다. 다시 설치하거나 업그레이드할 때 같은 값을 써야 한다(바뀌면 API 가 DB 에 접속하지 못한다)
[ -s ~/.arg-db-password ] || (umask 077; openssl rand -hex 16 > ~/.arg-db-password)
helm upgrade --install arg deploy/helm/arg -n arg -f deploy/providers/k3s/values.yaml \
  --set ingress.host=$HOST --set api.publicOrigin=https://$HOST \
  --set networkPolicy.kubeApiCidr=$NODE_IP/32 --set localPostgres.password=$(cat ~/.arg-db-password) --wait
kubectl -n arg get pods,certificate      # 모두 Running, 인증서 READY=True (발급에 1~2분)
```

## 5. 로그인
```sh
kubectl -n arg get secret arg-admin-bootstrap -o jsonpath='{.data.password}' | base64 -d; echo
```
`https://<내 주소>` 에서 아이디 `admin` 과 이 임시 비밀번호로 로그인하고 새 비밀번호로 바꾼다. 첫 화면은 비어 있는 것이 정상이다. 프로젝트를 만든다:
```sh
curl -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' -d '{"slug":"my-agent","name":"My agent"}' https://$HOST/v1/projects
```
다음 순서(데이터셋 → 정책 → 실행)는 [getting-started.md](../getting-started.md#3-rest-api로-데이터-시드).

## 6. 웹에서 모델 평가까지 돌리려면 (선택)
모델 제공사의 키와 주소를 준다. 절차는 [zadara.md 7.1절](zadara.md#71-웹에서-클러스터-평가-돌리기-2026-11-15-실측)과 같고 네임스페이스만 `arg` 로 바꾼다. 이 빠른 설치 환경에서 실제 모델 평가까지 돌려 보지는 않았다. CI 에서 평가하고 결과만 올리는 방식은 이 설정이 필요 없다.

## 문제가 생기면
| 증상 | 확인 |
|---|---|
| `ImagePullBackOff` | 게시된 태그인지 확인(`deploy/providers/k3s/values.yaml` 의 `tag`), 서버가 x86_64 인지 확인 |
| 인증서가 `READY=False` | `kubectl -n arg describe challenge`. 도메인이 서버를 가리키는지, 80 이 전체에 열렸는지 |
| `arg-api` 가 Ready 가 되지 않음 | `kubectl -n arg logs deploy/arg-api`, `kubectl -n arg get pods` 에서 DB 상태 |

지우기: `helm -n arg uninstall arg && kubectl delete namespace arg arg-eval && rm ~/.arg-db-password`(DB 데이터도 지워진다).
