# ADR-0004: API 키 owner 매핑

- 상태: 채택 (이슈 #290, #28 결정 D 의 후속). 마이그레이션 0015.
- 되돌리기: 0015 downgrade 로 컬럼·제약·enum 을 제거한다. 기존 키는 그대로 남는다.

## 결정

`ApiKey` 에 세 컬럼을 추가했다.

| 컬럼 | 의미 | 백필 |
|---|---|---|
| `owner_type` | enum `user`/`team`, NOT NULL | 전부 `user` |
| `owner_id` | `users.id` 또는 `teams.id`, nullable, 다형이라 FK 없음 | `users.subject = api_keys.subject` 로 매칭되면 그 `users.id`, 없으면 NULL |
| `org_id` | 키가 속한 조직, NOT NULL, FK | 기본 조직 |

- DB 제약: `owner_type = 'user' OR owner_id IS NOT NULL`(SQLite·PostgreSQL 공통 CHECK). 팀 소유 키는 owner_id 가 반드시 있다.
- 같은 조직 검증은 API 가 한다(`owner_id` 가 다형이라 DB 로 표현할 수 없다).
- `api_keys` 는 프로젝트 컬럼이 없다(키는 subject 단위 인증). 그래서 이슈의 "키의 프로젝트 org" 백필은 **기본 조직**으로 대체했다. 이후 발급분은 요청의 `project` 로 org 를 정한다.
- 파일 토큰 주체는 `users` 행이 없어 `owner_id` 가 NULL 인 user 소유 키가 된다(허용).

## 발급 API (`POST /v1/keys`)

추가 필드(모두 선택): `owner_type`(`user`|`team`, 기본 `user`), `owner_id`, `project`(slug).

- 기본: 키 주체(`subject`)의 사용자 소유. `project` 를 주면 그 프로젝트의 org 가 `org_id` 가 된다(접근 권한 없는 프로젝트는 존재 여부를 숨기려 422).
- `owner_type=team`: `project` 와 `owner_id`(팀 id)가 필수다. 허용 대상은 플랫폼 관리자 또는 해당 프로젝트 admin(합성 역할 포함)이다. 권한이 없으면 403.
  팀은 그 프로젝트의 `team_id` 와 같아야 하고 팀의 org 가 프로젝트의 org 와 같아야 한다. 다른 팀·다른 조직·팀 없는 프로젝트·없는 팀은 422.
- 응답과 목록에 `owner_type`·`owner_id`·`org_id` 가 들어간다. 감사 `apikey.create` 의 detail 에도 같은 값이 남는다.
- 팀 소유 키의 인증 주체는 여전히 발급 `subject` 다. 팀 권한을 키가 갖는 것은 아니다(ADR-0002: DB 키는 합성 제외). owner 는 귀속·감사 표시 용도다.

## 게이트웨이 가상 키: 해당 없음

현재 운영 게이트웨이는 Upstage 직결이라 가상 키가 없다. 가짜 호출을 만들지 않았다. 키 행과 감사 행은 한 트랜잭션으로 커밋한다
(`create_key` 의 `db.flush()` 와 `db.commit()` 사이). 게이트웨이 EPIC(#45)에서 가상 키 발급이 생기면 그 호출을 이 자리(commit 이전)에 넣어,
실패하면 키 행이 롤백되어 고아 키가 생기지 않게 한다. 폐기 쪽 동기화는 그때 같이 설계한다.
