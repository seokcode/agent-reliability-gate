#!/usr/bin/env bash
# 백업이 실제로 복구되는지 확인한다: 임시 DB(arg_restore_check)에 복원해 테이블별 행 수를 원본과 비교하고, 끝나면 임시 DB 를 지운다.
# 원본 DB(arg)는 건드리지 않는다. 사용: deploy/db/restore_check.sh <백업파일>
set -euo pipefail
DUMP="${1:?백업 파일 경로가 필요하다}"
# 데이터베이스 컨테이너/파드에서 명령을 실행하는 접두어. 로컬 시험: ARG_PG_EXEC="docker exec -i arg-pg-test", 클러스터: ARG_PG_EXEC="kubectl -n arg-data exec -i <pod> --"
PGX="${ARG_PG_EXEC:?ARG_PG_EXEC 를 설정하세요(예: docker exec -i arg-pg-test)}"
PSQL="$PGX psql -U arg -v ON_ERROR_STOP=1 -At"
counts() { for t in projects workspaces members datasets policies evaluation_runs comparisons release_decisions audit_log; do
  echo "$t=$($PSQL -d "$1" -c "select count(*) from $t")"; done; }
$PSQL -d postgres -c "drop database if exists arg_restore_check" -c "create database arg_restore_check"
trap '$PSQL -d postgres -c "drop database if exists arg_restore_check" >/dev/null' EXIT
$PGX pg_restore -U arg -d arg_restore_check --no-owner < "$DUMP"
A="$(counts arg)"; B="$(counts arg_restore_check)"
if [ "$A" = "$B" ]; then echo "복구 확인 통과(테이블 9개 행 수 일치)"; echo "$B"; else echo "복구 결과가 원본과 다르다" >&2; diff <(echo "$A") <(echo "$B") >&2 || true; exit 1; fi
