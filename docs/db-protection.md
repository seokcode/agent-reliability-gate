# DB 보호: 서버 인증서 검증, 노드 밖 백업, 복구 리허설 (#355)

대상은 Zadara 단일 노드 프로파일이다. DB VM 은 PostgreSQL 17.11 단일 인스턴스이고 HA 가 아니다. 아래는 2026-12-10에 실제로 바꾸고 잰 결과다.

## 1. 서버 인증서 검증(`sslmode=verify-full`)
이전에는 `sslmode=require` 였고 서버 인증서가 자체 서명(snakeoil)이라 검증하지 않았다.

1. 운영자 PC에서 전용 CA(EC P-256, 10년)와 서버 인증서(SAN = DB VM 사설 IP, 2년)를 만든다. CA 키는 운영자 PC 밖으로 내보내지 않는다.
2. DB VM 의 `/etc/postgresql/17/main/tls/` 에 서버 인증서·키(postgres 소유, 키 0600)를 두고 `conf.d/arg-tls.conf` 에 `ssl_cert_file`·`ssl_key_file` 을 쓴 뒤 `pg_reload_conf()`. 재시작은 필요 없다.
3. 클러스터에 CA 만 Secret 으로 넣는다: `kubectl -n arg-data create secret generic arg-db-ca --from-file=ca.crt=ca.crt`.
4. 차트 값 `database.caSecret.name=arg-db-ca` 로 DB 를 쓰는 파드 5개(api, migrate, bootstrap-admin, db-backup, db-restore-check)에 CA 를 마운트하고 `PGSSLROOTCERT` 를 넣는다.
5. DB URL Secret(`arg-db-external`)의 `sslmode=require` 를 `verify-full` 로 바꾸고 `helm upgrade`. 바꾸기 전 Secret 은 운영자 PC에 백업한다.

확인(2026-12-10, Helm rev 52):
- API 파드: `PGSSLROOTCERT=/etc/arg/db-ca/ca.crt`, URL `sslmode=verify-full`, `pg_stat_ssl.ssl = true`
- 다른 CA(시스템 CA 묶음)를 주면 `certificate verify failed` 로 연결 거부
- `arg db check` 정상, 백업 Job 성공, `/readyz` `database: true`, 공개 URL e2e 38/38

되돌리기: `arg-db-external` 을 백업본으로 되돌리고 `database.caSecret.name` 을 비운 채 `helm upgrade`. DB VM 은 `conf.d/arg-tls.conf` 를 지우고 reload 하면 snakeoil 로 돌아간다.

갱신: 서버 인증서 만료(2028-12-09) 전에 같은 CA로 다시 발급해 DB VM 파일만 바꾸고 reload 한다. 클러스터 쪽은 바꿀 것이 없다.

## 2. 노드 밖 백업
`pg_dump` CronJob 은 K3s 노드의 local-path PVC 에 쓴다. 노드를 잃으면 덤프도 잃는다. Zadara 계정에는 S3 호환 오브젝트 스토리지가 없어(EC2 호환 API `/api/v2/aws/s3` 404) 대상은 **클라우드 밖 운영자 머신**으로 정했다.

```sh
KUBECONFIG=… ARG_OFFNODE_DIR=<보관 위치> deploy/db/offnode-pull.sh   # 최신 3개를 복사, sha256 대조, 14개 보관
```
읽기 전용 파드로 PVC 를 마운트해 복사하고, 끝나면 파드를 지운다. 덤프 내용은 출력하지 않는다. 보관 위치는 권한 0700 이고 Git 에서 제외한다. 2026-12-10 실행: 덤프 3개 복사, 체크섬 일치.

남은 한계: 자동 주기 실행이 아니다(운영자가 돌린다). DB VM 볼륨 스냅샷은 같은 Zadara 존 안에 있다.

## 3. 복구 리허설
DB VM 에서 최신 덤프를 **새 DB** `arg_restore_rehearsal` 에 복원하고 행 수를 확인한 뒤 지운다. 운영 DB `arg` 는 건드리지 않는다.

| 항목 | 값 |
|---|---|
| 덤프 | `arg-20261210T123617Z.dump`(936,196 bytes, 0022 적용 전) |
| 복원 시간 | 1.95초(`createdb` + `pg_restore --exit-on-error`) |
| 복원본(projects, decisions, runs, audit, 리비전) | 3, 70, 128, 638, 0021 |
| 운영(복원 시점) | 4, 77, 135, 684, 0022 |

차이는 덤프 이후 생긴 e2e·데모 레코드와 0022 적용분이다. 같은 덤프를 운영자 PC의 PostgreSQL 17에도 복원해 0022까지 올리고 e2e 38/38 을 확인했다([migration-rollout.md](migration-rollout.md)).

## 4. 5432 외부 비공개 점검
```sh
deploy/db/check-exposure.sh <공인 IP> [...]     # 클라우드 밖에서. 5432 가 하나라도 열리면 종료 코드 1
```
배포의 모든 공인 IP(노드 EIP, bastion)를 넣는다. 2026-12-10: 공인 IP 2개 모두 5432 닫힘. DB VM 은 공인 IP 가 없고 `pg_hba.conf` 는 K3s 노드 `/32` 의 `hostssl` 만 받으며 나머지는 `reject` 다.
