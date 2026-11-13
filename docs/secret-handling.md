# 시크릿 공유·로테이션 가이드

> 운영 가이드이며 법률·보안 감사가 아닙니다. 이 문서에는 시크릿 값이 없습니다(위치·종류만 기재).

## 1. 목록·보관 위치·열람 경계

모두 git-ignored이며 커밋하지 않습니다.

| 시크릿 | 위치 | 공유 여부 |
|---|---|---|
| Google OAuth client_secret (installed-app) | `credentials/ccoe-auth-local.json` | 필요 시 최소 인원 |
| Zadara 계정/사용자/URL, storage access/secret key, Upstage API key, ARG web admin/approver dev 토큰 | `.env` | 필요 시 최소 인원 |
| Google OAuth refresh/access 토큰 | `scripts/token.json` | **로컬 전용** |
| ARG dev API 토큰 (sha256 해시 + 평문) | `scripts/secrets/tokens.{json,env}` | **로컬 전용** |
| bastion SSH 키, k3s operator SSH 키, kubeconfig | `~/.arg/zadara/` | **로컬 전용, 공유 금지** |
| 클러스터 k8s Secret | `arg-data/arg-api-tokens`, `arg-data/arg-db-external`(외부 DB) 또는 `arg-db`(로컬 번들), `arg-eval/arg-eval-job-token` | 클러스터 내부 |

- 현재 내부 인프라 시트를 약 6명이 열람하며 수동 공유입니다(secret manager 없음). 시트에는 위치·절차만 두고 값은 두지 않습니다.
- SSH 키·kubeconfig·refresh 토큰은 개인 머신에만 두고 어떤 경로로도 전달하지 않습니다. 필요한 사람은 각자 발급받습니다.

## 2. 로테이션 절차 (노출 의심 시)

공통: 먼저 **폐기/교체 → 소비처 갱신 → 동작 확인** 순서로 하고, 노출 범위가 불명확하면 해당 시크릿을 모두 교체합니다.

1. **Google client_secret**: GCP console에서 새 시크릿 발급 → `credentials/ccoe-auth-local.json` 교체 → 이전 시크릿 비활성화 → `scripts/token.json` 삭제 후 재인증.
2. **Zadara storage keys**: zCompute에서 새 access/secret key 생성 → `.env` 갱신 → 사용처 확인 후 이전 키 삭제.
3. **Upstage API key**: provider console에서 새 키 발급 → `.env` 갱신 → 이전 키 폐기.
4. **ARG dev 토큰**: `scripts/secrets/` 삭제 후 `scripts/make_dev_tokens.py` 재실행(기존 파일이 있으면 덮어쓰지 않고 거부하므로 먼저 삭제) → 새 `scripts/secrets/tokens.*`와 `.env`의 web 토큰 갱신 → k8s Secret(`arg-api-tokens`, `arg-eval-job-token`) 갱신 → helm upgrade로 파드 재기동.
5. **SSH 키**: 새 keypair 생성 → 노드 재프로비저닝(새 공개키 반영) → 이전 키 제거. kubeconfig도 클러스터 인증서/토큰 기준으로 재발급.

## 3. 원칙

- 값은 Git, 문서, 채팅, shell history, CLI 인자에 넣지 않습니다. 파일·환경변수·stdin(`read -s` 등)으로 전달합니다.
- 실수로 커밋/공유했다면 삭제만으로 끝내지 말고 해당 시크릿을 **교체**합니다.
- 향후 secret manager 도입(공유 시트 대체)을 검토합니다.
