# 외부(기존) PostgreSQL 에 ARG 연결하기

이미 운영 중인 PostgreSQL 을 ARG 의 DB 로 쓰는 방법입니다. **지원되는 경로입니다** — ARG 는 `ARG_DATABASE_URL` 하나로 DB 를 찾고, 차트는 `arg-db` Secret 의 `url` 키를 그 환경변수로 넘길 뿐입니다. 새 기능이 아니라 설정 문서입니다.

> 번들 DB 가 기본입니다. `helm install` 한 번이면 PostgreSQL 컨테이너가 클러스터 안에 자동으로 뜹니다(`localPostgres.enabled=true`). 이 문서는 외부 DB(RDS, Cloud SQL, DB VM 등)로 전환할 때 쓰는 방법입니다. 단일 노드에서는 번들 DB 로 충분합니다. 멀티 노드·HA 운영에서는 외부 관리형 DB 를 권장합니다.

> 검증 범위: 마이그레이션·API·백업/복구 스크립트는 **PostgreSQL 17(컨테이너)과 18** 에서 실행해 확인했습니다. 클러스터 밖 **VM 의 PostgreSQL 17.11(PGDG, `sslmode=require`, `hostssl` 전용)** 에 Zadara K3s 의 API 를 붙여 `/readyz`·로그인·쓰기를 확인했습니다(2026-11-12, [cloud/zadara.md](cloud/zadara.md) 6절). 관리형 서비스(RDS, Cloud SQL 등)와 `verify-full` 은 **확인하지 못했습니다**. 운영 DB 의 백업·고가용성·보존은 DB 소유자의 책임입니다.

## 1. 먼저 알아 둘 것
- 번들 DB(`localPostgres.enabled=true`, 기본값)와 외부 DB 는 **동시에 쓸 수 없습니다.** 번들을 켠 채 `api.secrets.databaseUrl` 을 다른 Secret 으로 바꾸면 `helm install` 이 실패합니다(조용한 불일치 방지). 외부 DB 를 쓰려면 `localPostgres.enabled=false` 로 두세요.
- 외부 DB 모드에서는 차트가 DB 나 `arg-db` Secret 을 대신 만들지 않습니다. 운영자가 빈 DB 와 접속 문자열을 준비합니다.

## 2. DB 쪽 준비
1. 빈 데이터베이스(예: `arg`)와 전용 로그인 역할(예: `arg_app`)을 만듭니다. 비밀번호는 DB 관리 도구에서 직접 설정하고 문서·셸 기록에 남기지 않습니다.
2. 마이그레이션이 하는 일: 테이블·인덱스·enum 타입을 만들고 `alembic_version` 테이블을 둡니다. 따라서 **대상 스키마(`public` 등)에 대한 CREATE 권한**(그 스키마의 소유자 권장)이 필요합니다. 슈퍼유저는 필요 없습니다.
3. 평소 API 는 읽기·쓰기만 합니다. 마이그레이션을 별도 역할로 돌리고 싶다면 같은 DB 에 대해 마이그레이션용 URL 로 `alembic upgrade head` 를 먼저 실행하세요(차트의 migrate hook 은 `arg-db` 의 URL 을 씁니다).
4. 백업 CronJob 을 켜면 `pg_dump` 가 모든 ARG 테이블을 읽을 수 있어야 합니다(같은 역할이면 충분). **복구 리허설**(`backup.restoreRehearsal.enabled`)은 임시 DB 를 만들므로 `CREATEDB` 권한이 필요합니다 — 없으면 DB 관리자가 임시 DB(`arg_restore_check`)를 만들어 두어야 합니다.

## 2-1. `arg db` CLI 로 연결·마이그레이션 확인하기 (#111)
빈(깡통) DB 에 ARG 스키마를 올리고, 연결·스키마 상태를 확인하는 CLI 입니다. 연결 대상은 **환경변수 `ARG_DATABASE_URL` 하나로만** 정해집니다(런타임에 연결을 바꾸는 기능은 없습니다 — 선언적). 모든 출력은 비밀값을 가립니다(호스트·DB명만 표시, 비밀번호 마스킹).

```bash
export ARG_DATABASE_URL="postgresql://arg_app:***@your-db:5432/arg?sslmode=require"

arg db current     # 현재 리비전 + EXPECTED_TABLES 대비 테이블 차이(없음/누락/초과)
arg db upgrade     # alembic upgrade head (빈 DB 에 전체 스키마 생성). --to <리비전> 으로 특정 버전까지
arg db check       # 연결 + 스키마가 head 인지 검사. 종료 코드로 보고 → CI·헬스체크용
```

`arg db check` 종료 코드:

| 코드 | 의미 |
|---|---|
| 0 | 정상(연결 가능 + 스키마가 head + drift 없음) |
| 1 | 연결은 되지만 스키마가 뒤처짐(미마이그레이션/밀린 마이그레이션) 또는 테이블 drift. 밀린 마이그레이션 id 를 안내 |
| 2 | DB 에 연결할 수 없음(또는 `ARG_DATABASE_URL` 미설정) |

전형적 흐름: 빈 DB 를 만든 뒤 `arg db check`(→ exit 1, 미마이그레이션) → `arg db upgrade`(스키마 생성) → `arg db check`(→ exit 0). 차트의 migrate hook 과 같은 일을 로컬·수동으로 하는 경로입니다.

## 3. 연결 문자열 (Secret `arg-db` 또는 운영자가 정한 이름(예: `arg-db-external`), 키 `url`)
형식은 둘 다 받습니다. ARG 가 `postgresql://` 를 psycopg 3 드라이버 형식으로 자동 변환합니다(`arg/db/session.py`).
```
postgresql://<user>:<password>@<host>:5432/<database>?sslmode=require
postgresql+psycopg://<user>:<password>@<host>:5432/<database>?sslmode=require
```
- `sslmode`: 외부 DB 는 `require` 이상을 권장합니다(`verify-full` 이면 서버 인증서를 검증할 CA 를 컨테이너에 제공해야 하는데, 이 차트는 CA 마운트를 아직 지원하지 않습니다 — **미지원**). 현재 Zadara 구성(클러스터 밖 DB VM)은 `sslmode=require` 입니다(자체 서명 인증서, 서버 인증서 미검증).
- 비밀번호에 `@ : / ? #` 가 들어 있으면 URL 인코딩(퍼센트 인코딩)해야 합니다.

### Secret 만들기(값을 셸 기록에 남기지 않는 방법)
```bash
# 값은 파일이나 stdin 으로만 전달합니다. 예: 비밀번호를 담은 파일 한 줄짜리 url.txt (권한 600, 사용 후 삭제)
kubectl -n <릴리스 네임스페이스> create secret generic arg-db --from-file=url=./url.txt
shred -u ./url.txt 2>/dev/null || rm -f ./url.txt
```
자세한 취급 원칙은 [시크릿 가이드](secret-handling.md).

## 4. 차트 설정
```bash
helm upgrade --install arg deploy/helm/arg -n <ns> \
  --set localPostgres.enabled=false \
  --set api.secrets.databaseUrl.name=arg-db --set api.secrets.databaseUrl.key=url \
  ... (이미지 digest, networkPolicy 값 등 기존 설치 값)
```
- `networkPolicy.enabled=true` 인 경우 기본 정책은 **같은 클러스터의 `networkPolicy.dbNamespace` 파드로만** DB egress 를 허용합니다. 클러스터 밖 외부 DB 로 나가려면 `--set networkPolicy.externalDb.cidr=<DB 주소>/32 --set networkPolicy.externalDb.port=5432` 를 주세요(API·마이그레이션·백업 파드에만 그 CIDR 하나와 포트가 열립니다, 이슈 #72; k3d 에서 허용·차단을 실측). 비워 두면 외부 DB 규칙은 생기지 않습니다. 호스트 이름(DNS) 대신 **IP/CIDR** 로 지정해야 합니다(NetworkPolicy 는 이름으로 지정할 수 없음).
- 설치 후 확인: `kubectl -n <ns> port-forward svc/arg-api 8000:8000` 한 뒤 `/readyz` 가 `"database": true`.

## 5. 문제 해결
| 증상 | 확인 |
|---|---|
| migrate Job 이 `permission denied for schema public` | 역할에 대상 스키마 CREATE 권한 부여(PostgreSQL 15 이상은 `public` 스키마의 기본 CREATE 권한이 줄었습니다) |
| API `/readyz` 가 `database: false` | URL·방화벽·`sslmode`, NetworkPolicy 의 DB egress |
| `ModuleNotFoundError: psycopg2` 류 | URL 앞부분이 `postgresql://` 또는 `postgresql+psycopg://` 인지(다른 드라이버 접미사 금지) |
| `install` 이 "localPostgres.enabled=true 인데 …" 로 실패 | 위 1번: 로컬 번들과 외부 DB 는 동시에 쓸 수 없음 |
