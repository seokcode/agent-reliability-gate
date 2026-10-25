#!/usr/bin/env bash
# ARG PostgreSQL 논리 백업(pg_dump custom 형식). 로컬/클러스터 DB 실행 접두어(ARG_PG_EXEC)를 받는 초안이며, 운영 백업 주기·보관·암호화는 인프라(동석) 결정 사항이다.
# 사용: ARG_PG_PASSWORD 불필요(컨테이너 안에서 실행). 결과 파일은 저장소에 넣지 않는다(*.dump 는 gitignore).
#   deploy/db/backup.sh [출력파일]
set -euo pipefail
# 데이터베이스 컨테이너/파드에서 명령을 실행하는 접두어. 로컬 시험: ARG_PG_EXEC="docker exec -i arg-pg-test", 클러스터: ARG_PG_EXEC="kubectl -n arg-data exec -i <pod> --"
PGX="${ARG_PG_EXEC:?ARG_PG_EXEC 를 설정하세요(예: docker exec -i arg-pg-test)}"
OUT="${1:-arg-$(date +%Y%m%d-%H%M%S).dump}"
$PGX pg_dump -U arg -d arg --format=custom --no-owner > "$OUT"
test -s "$OUT" || { echo "백업 파일이 비어 있다" >&2; exit 1; }
echo "백업 완료: $OUT ($(wc -c < "$OUT") bytes)"
