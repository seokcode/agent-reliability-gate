# 로컬 전체 스택 (시연·E2E)

ARG PostgreSQL + 마이그레이션 + API + Web 을 Docker 로 띄운다. 쿠버네티스가 아니며(Zadara 배포는 별도), LiteLLM·Langfuse 는 포함하지 않는다.

```bash
python deploy/local/make_tokens.py                 # 토큰 해시(tokens.json)와 평문(tokens.env)을 secrets/ 에 만든다(git 제외)
export ARG_PG_PASSWORD=<임의의 긴 값>               # 저장소·문서에 쓰지 않는다
docker compose -f deploy/local/docker-compose.yml up -d --build
set -a; . deploy/local/secrets/tokens.env; set +a
python scripts/e2e.py --api http://127.0.0.1:18000  # 20단계 E2E (not_ready/fail/override/RBAC/감사)
```

- Web: http://127.0.0.1:18080 (토큰 입력 후 사용, 평문 토큰은 `secrets/tokens.env`)
- API: http://127.0.0.1:18000 (`/docs`, `/readyz`, `/metrics`)
- DB 포트는 호스트에 공개하지 않는다. 백업·복구 확인: `deploy/db/backup.sh`, `deploy/db/restore_check.sh <파일>`.
- 정리: `docker compose -f deploy/local/docker-compose.yml down -v` (볼륨까지 삭제)
