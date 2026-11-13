#!/usr/bin/env bash
# 앱 업데이트 재배포: 레지스트리 없이 이미지를 노드에 넣고 helm upgrade 한다 (#41).
# push-images.sh(이미지 전달) + helm upgrade --install 을 한 흐름으로 묶는다.
# provider 비종속. 비밀값(토큰 등)은 이 스크립트가 만들지 않는다 — Secret 은 운영자가 미리 만든다.
#
# 필수 env: push-images.sh 와 동일 (ARG_NODE_HOST/USER/KEY/PLATFORM [+ ARG_BASTION*])
#   KUBECONFIG           대상 클러스터 kubeconfig (bastion 터널 포함 설정)
#   ARG_NAMESPACE        릴리스 네임스페이스 (예: arg-data)
#   ARG_VALUES           helm values 파일 (예: deploy/providers/zadara/values.yaml)
# 선택 env:
#   ARG_RELEASE          helm 릴리스 이름 (기본: arg)
#   ARG_IMAGE_TAG        이미지 태그 (기본: git short SHA). push 와 반드시 같은 값
#   ARG_SET              추가 --set 인자 (예: "networkPolicy.kubeApiCidr=<노드 private IP>/32")
#   ARG_SKIP_PUSH=1      이미지 전달을 건너뛰고 helm 만 (이미 push 한 경우)
#
# 사용: KUBECONFIG=... ARG_NAMESPACE=arg-data ARG_VALUES=... ARG_NODE_HOST=... \
#       ARG_PLATFORM=linux/amd64 ... ./deploy/registryless/redeploy.sh
set -euo pipefail

: "${KUBECONFIG:?KUBECONFIG 필요}"
: "${ARG_NAMESPACE:?ARG_NAMESPACE 필요}"
: "${ARG_VALUES:?ARG_VALUES 필요}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TAG="${ARG_IMAGE_TAG:-$(cd "$ROOT" && git rev-parse --short=12 HEAD)}"
RELEASE="${ARG_RELEASE:-arg}"

if [[ "${ARG_SKIP_PUSH:-0}" != "1" ]]; then
  echo "== 이미지 전달 (push-images.sh) =="
  ARG_IMAGE_TAG="$TAG" "$ROOT/deploy/registryless/push-images.sh"
fi

echo "== 클러스터 연결 확인 =="
kubectl get nodes >/dev/null || { echo "ERROR: 클러스터에 연결 불가(KUBECONFIG/터널 확인)"; exit 1; }

# 현재 리비전 기록(롤백용)
prev_rev="$(helm -n "$ARG_NAMESPACE" history "$RELEASE" -o json 2>/dev/null | python3 -c 'import sys,json;h=json.load(sys.stdin);print(h[-1]["revision"] if h else 0)' 2>/dev/null || echo 0)"

echo "== helm upgrade --install ($RELEASE, tag=$TAG) =="
set_args=(--set "image.allowTag=true"
          --set "image.api.tag=${TAG}"
          --set "image.web.tag=${TAG}"
          --set "image.eval.tag=${TAG}"
          --set "image.api.repository=arg-api"
          --set "image.web.repository=arg-web"
          --set "image.eval.repository=arg-eval-runner")
if [[ -n "${ARG_SET:-}" ]]; then
  IFS=' ' read -r -a extra <<< "$ARG_SET"
  for kv in "${extra[@]}"; do set_args+=(--set "$kv"); done
fi

if helm -n "$ARG_NAMESPACE" upgrade --install "$RELEASE" "$ROOT/deploy/helm/arg" \
     -f "$ROOT/$ARG_VALUES" "${set_args[@]}" --timeout 6m --wait; then
  echo "== 검증 (/readyz) =="
  kubectl -n "$ARG_NAMESPACE" rollout status deploy/arg-api --timeout=120s
  echo "OK — 재배포 완료 (tag=$TAG). /readyz·E2E 로 최종 확인 권장:"
  echo "   kubectl -n $ARG_NAMESPACE port-forward svc/arg-api 18000:8000 &"
  echo "   python scripts/e2e.py --api http://127.0.0.1:18000"
else
  echo "!! helm upgrade 실패."
  if [[ "$prev_rev" != "0" ]]; then
    echo "   이전 리비전으로 롤백하려면: helm -n $ARG_NAMESPACE rollback $RELEASE $prev_rev"
  fi
  exit 1
fi
