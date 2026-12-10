# 마이그레이션 적용·롤백 절차 (#352)

운영 DB(Zadara DB VM, PostgreSQL 17.11)에 Alembic 마이그레이션을 올리는 순서다. 2026-12-10에 0021에서 0022로 올릴 때 이 순서를 그대로 밟았다(0020은 그 전에 적용돼 있었다).

## 1. 적용 전 백업
1. `pg_dump`: CronJob에서 일회성 Job을 만든다.
   ```sh
   kubectl -n arg-data create job --from=cronjob/arg-db-backup predeploy-<sha>-<date>
   kubectl -n arg-data wait --for=condition=complete job/predeploy-<sha>-<date> --timeout=180s
   kubectl -n arg-data logs job/predeploy-<sha>-<date>     # "backup ok: arg-<ts>.dump <bytes>"
   ```
2. DB VM 데이터 볼륨 스냅샷(Zadara EC2 호환 API `create-snapshot`). 설명에 커밋과 이슈 번호를 적는다.
3. 덤프를 노드 밖으로 복사한다: `deploy/db/offnode-pull.sh`([db-protection.md](db-protection.md) 2절).

## 2. 사본에서 먼저 적용
덤프를 일회용 PostgreSQL 17에 복원하고, 올릴 커밋의 코드로 마이그레이션·점검·e2e를 돌린다. 복원본은 끝나면 지운다(운영 데이터다).
```sh
createdb arg_copy && pg_restore -d arg_copy --no-owner --no-privileges arg-<ts>.dump
export ARG_DATABASE_URL=postgresql+psycopg://…/arg_copy
arg db upgrade && arg db check
alembic downgrade <이전 리비전> && alembic upgrade head && arg db check    # 롤백 경로도 시험
# 사본 DB 로 API 를 띄우고 scripts/e2e.py
dropdb arg_copy
```

## 3. 운영 적용
`deploy/registryless/redeploy.sh`가 이미지를 넣고 `helm upgrade`를 한다. 마이그레이션은 Helm hook Job(`arg-migrate`, `alembic upgrade head`)이 서버보다 먼저 돈다. 적용 뒤 확인:
```sh
kubectl -n arg-data exec deploy/arg-api -- arg db current    # head 와 같아야 한다
kubectl -n arg-data exec deploy/arg-api -- arg db check      # "정상: … 스키마가 head 다"
```

## 4. 실패 시 롤백
1. 이미지: `helm -n arg-data rollback arg <이전 리비전>`. 이전 이미지는 노드 containerd 에 남아 있다(지우지 않는다, [cloud/zadara.md](cloud/zadara.md) 함정 5).
2. 스키마: 새 코드가 쓰는 열·테이블만 되돌린다. 이전 이미지는 추가된 테이블·열을 읽지 않으므로 대개 스키마는 그대로 두고 이미지만 되돌려도 된다. 꼭 내려야 하면 API 를 0개로 줄인 뒤 migrate 이미지로 `alembic downgrade <리비전>`.
3. 데이터: 위로도 안 되면 1절 덤프에서 복원한다([db-protection.md](db-protection.md) 3절, 실측 2초).

**내리면 지워지는 데이터**(사본에서 확인):
| 내리는 리비전 | 지워지는 것 |
|---|---|
| 0022 → 0021 | `notification_channels`, `notification_outbox`(알림 채널·전송 기록) |
| 0021 → 0020 | 사람 검토 기록 열과 결정 부가 정보(#336·#329) |
| 0020 → 0019 | `release_decisions.mode`. 다시 올리면 모든 결정이 `enforce` 가 된다(관찰 모드 기록이 사라진다) |

## 2026-12-10 실행 기록
| 단계 | 결과 |
|---|---|
| 적용 전 `pg_dump` | `arg-20261210T123617Z.dump`, 936,196 bytes, sha256 `366c73f0…` |
| 사본 복원·적용 | 0021 → 0022 성공, `arg db check` drift 없음(32 테이블) |
| 사본 롤백 시험 | 0022 → 0019 1초, 0019 → 0022 1초 미만, 행 수 변화 없음(결정 70건) |
| 사본 e2e | `scripts/e2e.py` 38/38 |
| 운영 적용 | Helm rev 51, 이미지 `6a8263ac3145`, `arg db current` = 0022, drift 없음 |
| 적용 후 스냅샷 | DB 데이터 볼륨 스냅샷 1건(설명 `arg-db-data post-0022 20261210 (#352)`) |
| 운영 e2e | 공개 URL `scripts/e2e.py` 38/38 |
