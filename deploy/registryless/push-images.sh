#!/usr/bin/env bash
# 레지스트리 없이 로컬 빌드 이미지를 원격 K3s 노드의 containerd 로 넣는다 (#38).
# GHCR push 권한이 없거나(write:packages 부재) 클러스터에 registry egress 가 없을 때 쓴다.
# provider 비종속: 노드 주소·bastion·플랫폼을 환경변수로 받는다(특정 클라우드 하드코딩 없음).
#
# 필수 env (deploy/registryless/target.env.example 참고):
#   ARG_NODE_HOST        K3s 노드 private IP (예: 10.0.0.10)
#   ARG_NODE_USER        노드 SSH 사용자 (예: ubuntu)
#   ARG_NODE_KEY         노드 SSH private key 경로 (예: ~/.arg/zadara/arg-k3s-operator-dkim)
#   ARG_PLATFORM         노드 아키텍처에 맞춘 플랫폼 (linux/amd64 | linux/arm64)
# 선택 env:
#   ARG_BASTION          bastion "user@host:port" (있으면 ProxyJump 경유). 없으면 노드에 직접 SSH
#   ARG_BASTION_KEY      bastion SSH key 경로 (ARG_BASTION 사용 시)
#   ARG_IMAGE_TAG        이미지 태그 (기본: git short SHA). 'latest'/'dev' 금지 권장
#   ARG_STAGING_DIR      노드 임시 디렉토리 (기본: /var/lib/rancher/img-staging)
#   ARG_WEB_API_URL      web 이미지에 박을 브라우저용 API 주소(= 접속 host). 비우면 정적 데모 모드로 빌드된다
#                        (로그인·탭·관측이 없는 App.tsx). 운영 콘솔(ApiApp.tsx)을 쓰려면 반드시 접속 host 를 준다.
#
# 사용: ARG_NODE_HOST=... ARG_PLATFORM=linux/amd64 ... ./deploy/registryless/push-images.sh
set -euo pipefail

: "${ARG_NODE_HOST:?ARG_NODE_HOST 필요}"
: "${ARG_NODE_USER:?ARG_NODE_USER 필요}"
: "${ARG_NODE_KEY:?ARG_NODE_KEY 필요}"
: "${ARG_PLATFORM:?ARG_PLATFORM 필요 (linux/amd64 또는 linux/arm64)}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TAG="${ARG_IMAGE_TAG:-$(cd "$ROOT" && git rev-parse --short=12 HEAD)}"
STAGING="${ARG_STAGING_DIR:-/var/lib/rancher/img-staging}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# bastion ProxyJump 조립 (있을 때만)
SSH_PROXY=()
if [[ -n "${ARG_BASTION:-}" ]]; then
  bkey="${ARG_BASTION_KEY:?ARG_BASTION 사용 시 ARG_BASTION_KEY 필요}"
  bhostport="${ARG_BASTION%:*}"; bport="${ARG_BASTION##*:}"
  SSH_PROXY=(-o "ProxyCommand=ssh -i ${bkey} -p ${bport} -W %h:%p ${bhostport}")
fi
ssh_node() { ssh -o ConnectTimeout=30 -o StrictHostKeyChecking=accept-new ${SSH_PROXY[@]+"${SSH_PROXY[@]}"} -i "$ARG_NODE_KEY" "${ARG_NODE_USER}@${ARG_NODE_HOST}" "$@"; }
scp_node() { scp -o ConnectTimeout=30 -o StrictHostKeyChecking=accept-new ${SSH_PROXY[@]+"${SSH_PROXY[@]}"} -i "$ARG_NODE_KEY" "$1" "${ARG_NODE_USER}@${ARG_NODE_HOST}:$2"; }

echo "== 1. 노드 아키텍처 검사 (플랫폼 일치, #37) =="
node_arch="$(ssh_node 'uname -m')"
case "$node_arch" in
  x86_64)  want="linux/amd64" ;;
  aarch64) want="linux/arm64" ;;
  *) echo "알 수 없는 노드 arch: $node_arch"; exit 1 ;;
esac
if [[ "$ARG_PLATFORM" != "$want" ]]; then
  echo "ERROR: 노드 arch=$node_arch 는 $want 를 기대하는데 ARG_PLATFORM=$ARG_PLATFORM"
  echo "       arch 불일치 이미지는 CRI 가 조용히 무시하고 pull 로 폴백한다(#37)."
  exit 1
fi
echo "   노드 $node_arch → $ARG_PLATFORM OK"

echo "== 2. 이미지 빌드 ($ARG_PLATFORM, 태그 $TAG) =="
# 중립 이름(레지스트리 접두사 없음) → CRI 가 docker.io/library/* 로 정규화
# "이름:Dockerfile:target" 목록. macOS 기본 bash 3.2 에는 연관 배열(declare -A)이 없어 평범한 배열을 쓴다.
TARGETS=( "arg-api:deploy/docker/Dockerfile:api"
          "arg-eval-runner:deploy/docker/Dockerfile:eval"
          "arg-web:deploy/docker/Dockerfile.web:" )
NAMES=()
for spec in "${TARGETS[@]}"; do
  name="${spec%%:*}"; rest="${spec#*:}"; file="${rest%%:*}"; target="${rest#*:}"
  NAMES+=("$name")
  args=(buildx build --platform "$ARG_PLATFORM" -f "$ROOT/$file" -t "${name}:${TAG}" --load "$ROOT")
  [[ -n "$target" ]] && args=(buildx build --platform "$ARG_PLATFORM" -f "$ROOT/$file" --target "$target" -t "${name}:${TAG}" --load "$ROOT")
  # web 은 브라우저가 호출할 API 주소를 빌드 시점에 박는다(#83/#96). 비우면 정적 데모 모드로 빌드되어
  # 로그인·탭·관측이 없는 App.tsx 가 렌더된다(ApiApp.tsx 아님). 운영 콘솔을 쓰려면 ARG_WEB_API_URL 을 접속 host 로 준다.
  if [[ "$name" == "arg-web" ]]; then
    args+=(--build-arg "VITE_ARG_API_URL=${ARG_WEB_API_URL:-}")
    [[ -z "${ARG_WEB_API_URL:-}" ]] && echo "   ⚠ ARG_WEB_API_URL 이 비어 있어 web 을 정적 데모 모드로 빌드한다(운영 콘솔 아님)"
  fi
  echo "   build ${name}:${TAG}"
  docker "${args[@]}" >/dev/null
done

echo "== 3. save + 전송 + import (플랫폼 명시) =="
ssh_node "sudo mkdir -p ${STAGING} && sudo chown ${ARG_NODE_USER} ${STAGING}"
for name in "${NAMES[@]}"; do
  echo "   save ${name}:${TAG}"
  docker save "${name}:${TAG}" | gzip > "$WORK/${name}.tar.gz"
  scp_node "$WORK/${name}.tar.gz" "${STAGING}/${name}.tar.gz"
  echo "   import ${name} (${ARG_PLATFORM})"
  ssh_node "gunzip -c ${STAGING}/${name}.tar.gz | sudo k3s ctr -n k8s.io images import --platform ${ARG_PLATFORM} -" >/dev/null
done

echo "== 4. crictl 검증 (kubelet 뷰에 보여야 함) =="
seen="$(ssh_node "sudo k3s crictl images 2>/dev/null | grep -E 'arg-(api|web|eval)' | awk '{print \$1\":\"\$2}'" || true)"
echo "$seen"
for name in arg-api arg-web arg-eval-runner; do
  echo "$seen" | grep -q "${name}.*${TAG}" || { echo "ERROR: ${name}:${TAG} 가 crictl 에 안 보임 (arch 불일치 의심, #37)"; exit 1; }
done
ssh_node "rm -f ${STAGING}/*.tar.gz" || true

echo ""
echo "OK — 이미지 ${TAG} 가 노드 containerd(k8s.io)에 등록됨."
echo "다음: ARG_IMAGE_TAG=${TAG} ./deploy/registryless/redeploy.sh"
