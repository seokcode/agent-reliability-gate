#!/usr/bin/env bash
# 일회용 PostgreSQL 컨테이너로 #111 db CLI 의 postgres 경로를 실제 검증한다.
# OrbStack 에서는 127.0.0.1:PORT 포워딩이 타임아웃날 수 있어, 안 되면 컨테이너 IP(192.168.x.x:5432)로 폴백한다.
# 끝나면 컨테이너를 삭제한다.
set -euo pipefail

NAME="arg-pg-111-$$"
PW="argtestpw$$"
IMAGE="postgres:16-alpine"

cleanup() {
  docker rm -f "$NAME" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "== pulling/starting $IMAGE as $NAME =="
docker run -d --name "$NAME" -e POSTGRES_PASSWORD="$PW" -e POSTGRES_DB=arg -p 55432:5432 "$IMAGE" >/dev/null

# 컨테이너가 뜰 때까지 대기
echo "== waiting for postgres to accept connections =="
for i in $(seq 1 30); do
  if docker exec "$NAME" pg_isready -U postgres >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

# 1) 먼저 호스트포트(127.0.0.1:55432) 시도
HOSTPORT_URL="postgresql+psycopg://postgres:${PW}@127.0.0.1:55432/arg"
URL=""
echo "== probing host-port 127.0.0.1:55432 =="
if docker run --rm "$IMAGE" sh -c "PGPASSWORD=$PW pg_isready -h host.docker.internal -p 55432 -U postgres" >/dev/null 2>&1; then
  : # (host.docker.internal probe는 참고용)
fi
# 파이썬에서 직접 짧은 타임아웃으로 연결 시도
if timeout 8 python - "$HOSTPORT_URL" <<'PY' >/dev/null 2>&1
import sys
from sqlalchemy import create_engine, text
e = create_engine(sys.argv[1], connect_args={"connect_timeout": 5})
with e.connect() as c:
    c.execute(text("SELECT 1"))
PY
then
  URL="$HOSTPORT_URL"
  echo "   host-port OK"
else
  echo "   host-port timed out → falling back to container IP (OrbStack)"
  IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$NAME")
  echo "   container IP = $IP"
  URL="postgresql+psycopg://postgres:${PW}@${IP}:5432/arg"
fi

echo "== using ARG_TEST_DATABASE_URL (host/db only shown): ${URL%%:*}://postgres@...:/arg =="
export ARG_TEST_DATABASE_URL="$URL"
export ARG_REQUIRE_DB_TESTS=1

echo "== running pytest (requires_postgres) =="
python -m pytest tests/test_db_admin.py -v -o addopts="" 2>&1

echo "== also exercising the CLI directly against postgres =="
export ARG_DATABASE_URL="$URL"
# 스키마 초기화
python - <<PY
from sqlalchemy import create_engine, text
import os
e = create_engine(os.environ["ARG_DATABASE_URL"])
with e.begin() as c:
    c.execute(text("DROP SCHEMA public CASCADE")); c.execute(text("CREATE SCHEMA public"))
PY
echo "--- db check (expect exit 1) ---"; python -m arg.cli db check && echo "UNEXPECTED exit 0" || echo "exit=$?"
echo "--- db upgrade ---"; python -m arg.cli db upgrade; echo "exit=$?"
echo "--- db check (expect exit 0) ---"; python -m arg.cli db check; echo "exit=$?"
echo "--- db current ---"; python -m arg.cli db current; echo "exit=$?"

echo "== DONE =="
