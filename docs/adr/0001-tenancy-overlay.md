# ADR-0001: 조직·팀은 Project 위에 덮는 overlay 로 둔다

- 상태: 채택 (이슈 #28, 2026-11-16)
- 되돌리기: 스키마 추가분은 마이그레이션 0013 으로 되돌릴 수 있다. 권한 합성 전환(후속)부터는 되돌리기 어렵다.

## 배경

ARG 는 `Project` 가 최상위이고, 권한은 `Member(project_id, subject, role)` 로 프로젝트마다 준다. 조직·팀 개념이 없다.
`Workspace` 는 `Project` 아래의 이름 붙은 하위 단위(프로젝트 안에서 `name` 유일)이고, 지금은 권한이나 비용의 경계로 쓰이지 않는다.
팀별 예산·격리 요구가 생겼을 때 기존 프로젝트와 API 경로(`/v1/projects/{slug}/...`)를 깨지 않고 조직·팀을 얹어야 한다.

## 결정

1. **재배치하지 않는다.** `Project` 를 팀 아래로 옮기지 않는다. 조직(`organizations`)과 팀(`teams`)을 별도 테이블로 두고 `Project` 에 참조만 붙인다.
   - `projects.org_id`: NOT NULL. 마이그레이션이 `default` 조직을 만들고 기존 프로젝트를 모두 거기에 backfill 한 뒤 NOT NULL 로 올린다.
   - `projects.team_id`: NULL 허용. 팀에 속하지 않은 프로젝트가 정상 상태다. 팀을 지우면 `SET NULL`.
   - `teams` 는 `(org_id, slug)` 가 유일. `org_id` 는 조직 삭제 시 CASCADE.
2. **팀 소속은 `team_members(team_id, subject, role)`** 이고 `(team_id, subject)` 가 유일하다. `role` 은 `team_admin | member`.
   `subject` 는 `Member.subject`·`User.subject`·`ApiKey.subject` 와 같은 자연키다. 이 슬라이스에서는 `User` 로 외래키를 걸지 않는다(파일 토큰 주체는 `User` 행이 없다).
3. **프로젝트의 팀은 프로젝트의 조직 안에서만 고른다.** 다른 조직의 팀을 배정하는 경로는 API 에 없다(slug 를 프로젝트의 `org_id` 안에서 조회).
4. **`Workspace` 와의 관계.** `Team` 은 `Workspace` 를 대체하지도 포함하지도 않는다. 둘은 직교한다.
   - `Workspace` = 한 프로젝트 안의 작업 구분(프로젝트에 종속).
   - `Team` = 여러 프로젝트를 묶는 사람 단위(프로젝트와 N:1 로 연결).
   `Workspace` 는 이 변경에서 손대지 않는다. 쓰이지 않는 상태가 계속되면 별도 이슈로 폐기를 논의한다.
5. **기존 `Member` 는 그대로 둔다.** 유효 권한은 지금도 `project_access` 가 `Member`(또는 platform_admin)로 결정한다.
   "max(project Member, team, org)" 합성은 후속 이슈로 미룬다(ADR-0002).

## 이 슬라이스에 넣지 않는 것

- `Member.subject` 를 `User` 로 흡수하는 backfill 과 `Member.subject` 제거.
- 권한 합성 전환(point of no return).
- 게이트웨이 가상 키. (`ApiKey` owner(user|team) 매핑은 #290 에서 구현했다. `docs/adr/0004-api-key-owner.md`)
- 팀 단위 비용 rollup. 기존 `usage` 의 `team` 그룹은 결과 태그(`tags.team`) 기준이라 `team_id` 와 무관하다.

## 결과

- 기존 프로젝트·멤버·API 는 동작이 같다. 새 응답 필드(`org_id`, `team_id`)만 추가된다.
- `default` 조직은 고정 id(`00000000-0000-4000-8000-000000000001`)를 쓴다. 마이그레이션은 앱 코드를 import 하지 않고 같은 값을 복제해 둔다.

## 대안

- **Project 를 팀 아래로 재배치**: 모든 프로젝트 경로·FK·멤버십을 한 번에 바꿔야 하고 되돌릴 수 없다. 기각.
- **`Workspace` 를 팀으로 확장**: 프로젝트 하위라서 "여러 프로젝트를 한 팀이 소유"를 표현하지 못한다. 기각.
