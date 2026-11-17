# ADR-0003: 최초 관리자(bootstrap admin)

- 상태: 채택 (이슈 #28 결정 C, 2026-11-16). 기존 구현(#114)이 목적을 충족하며, 결정 C 의 env 방식과는 의도적으로 다르다.

## 이미 있는 것

- Helm 차트의 `bootstrap-admin` Job(`deploy/helm/arg/templates/bootstrap-admin-job.yaml`, #114)이 `helm install/upgrade` 훅으로 마이그레이션 직후(weight 5)에 실행된다.
- Job 은 `python -m arg.cli user create-admin --email <identifier> --if-not-exists` 를 실행한다. `identifier` 기본값은 `admin`(`bootstrapAdmin.identifier`).
- 비밀번호는 기본(`revealPassword=secret`)으로 차트가 만든 Secret `<release>-admin-bootstrap` 에 무작위 값으로 저장되고, Job 에는 환경변수(`--password-env`)로만 전달된다. argv 에 노출되지 않는다.
  로컬 개발용 `revealPassword=console` 은 Job 이 무작위 값을 1회 stdout 에 출력한다.
- `--if-not-exists` 로 멱등이다. 같은 식별자가 있으면 비밀번호를 바꾸지 않는다. 동시 실행의 `IntegrityError` 도 성공으로 처리한다.
- 생성된 계정은 `User.platform_admin = True`. 기본 비밀번호는 없다. 비밀번호 최소 길이를 검사한다.
- `bootstrapAdmin.enabled=false` 로 끄고 `arg user create-admin` 으로 직접 만들 수도 있다.

## 결정 C 와의 대응

| 결정 C 요구 | 현재 상태 |
|---|---|
| 최초 super-admin 을 사전 지정 | `bootstrapAdmin.identifier` 로 지정. env `ARG_BOOTSTRAP_ADMIN_SUBJECT` 는 없다 |
| 기본 비밀번호 금지 | 충족. 설치마다 무작위 값 |
| "DB 에 User 0명일 때만" 생성 | **해소(#290).** `--only-if-no-admin` 이면 플랫폼 관리자가 이미 있을 때 새 식별자를 거부한다. 플래그 없이 쓰면 이전 동작 그대로다("0명"이 아니라 "관리자 0명" 기준) |
| 최초 로그인 시 claim | **다름.** 로그인 시점이 아니라 설치 시점에 계정을 만든다. 외부 IdP 로그인이 없어 claim 대상이 없다 |
| audit 강제 | **해소(#290).** `create-admin` 이 `audit_log` 에 `user.bootstrap`(actor=`system`)을 기록한다 |
| env 미설정 시 fail-loud | 해당 없음. 식별자에 기본값(`admin`)이 있다 |

## 결정

1. 지금의 Job 방식을 **채택된 부트스트랩 경로**로 한다. 사람이 로그인하는 외부 IdP(OIDC)가 없는 한 "최초 로그인 claim"은 의미가 없다.
   OIDC 를 도입할 때 `ARG_BOOTSTRAP_ADMIN_SUBJECT` 기반 claim 을 다시 결정한다.
2. 이 슬라이스는 부트스트랩 코드를 바꾸지 않는다. 조직·팀 API 는 `platform_admin` 만 허용하므로(ADR-0002), 부트스트랩 관리자가 조직·팀을 만드는 첫 사용자다.
3. 갭 두 가지는 #290 에서 해소했다.
   - `create-admin` 은 새 계정을 만들 때 `audit_log` 에 `user.bootstrap` 을 같은 트랜잭션으로 기록한다(actor=`system`, target=`user`).
     detail 에는 `subject`·`identifier` 만 넣고 비밀번호는 넣지 않는다. 이미 있어 건너뛴 재실행은 기록하지 않는다.
   - `--only-if-no-admin`: 플랫폼 관리자가 한 명이라도 있으면, **없는 식별자**를 새로 만들지 않고 비0(1)로 종료하며 stderr 에 사유를 출력한다.
     같은 식별자의 재실행은 `--if-not-exists` 와 함께 쓰면 그대로 멱등(0)이다.
   - Helm: `bootstrapAdmin.onlyIfNoAdmin`(기본 `true`)이 Job 명령에 `--only-if-no-admin` 을 붙인다. 끄려면 `false`.
     기존 설치에서 관리자 식별자를 바꿔 업그레이드하면 Job 이 실패(backoffLimit 후 hook 실패)하는데, 이는 의도된 거부다. 식별자를 추가하려면 `onlyIfNoAdmin=false` 로 한 번 실행하거나 `arg user create-admin` 을 직접 쓴다.

## 보안 메모

- 비밀번호 Secret 은 설치한 클러스터 사용자만 읽을 수 있다. 값은 문서·로그·커밋에 쓰지 않는다.
- 부트스트랩 관리자 비밀번호는 **첫 로그인 뒤 바꿔야 쓸 수 있다(#313)**. 아래 "첫 로그인 비밀번호 변경 강제" 참고.

## 첫 로그인 비밀번호 변경 강제 (#313)

공개 전 필수 보안 항목이다. 임시(무작위) 비밀번호로 만든 계정은 웹 로그인 뒤 비밀번호를 바꾸기 전에는 다른 기능을 쓸 수 없다.

- **표시:** `users.must_change_password`(마이그레이션 0016, 기본 false). `create-admin` 이 `--random` 이거나 `--require-password-change` 이면 새 계정에 true 를 넣는다.
  Helm 부트스트랩 Job 은 두 명령(random/secret) 모두 `--require-password-change` 를 붙인다. `--if-not-exists` 로 건너뛴 기존 계정은 바꾸지 않는다.
- **막는 범위:** 쿠키 세션으로 인증한 요청이 `must_change_password` 계정이면 `GET /auth/me`, `PATCH /auth/password`, 로그아웃 외 모든 요청이 403(`X-ARG-Password-Change: required` 헤더)이다.
  표시는 매 요청 User 행에서 읽는다(캐시 없음). 웹 콘솔은 이 상태에서 비밀번호 변경 화면만 연다.
- **변경 API:** `PATCH /auth/password`(`current_password`, `new_password`). 현재 비밀번호를 확인하고(틀리면 403, 로그인과 같은 실패 카운터로 429 까지), 새 비밀번호는 최소 길이이고 현재 것·계정 식별자와 달라야 한다(422).
  쿠키 요청은 same-origin + JSON 검사(CSRF)를 본문 검증보다 먼저 한다. 성공하면 표시를 끄고 세션을 새로 발급한다.
- **감사:** `user.password_change`(`forced` 여부와 IP, 값 없음), 실패·시도 과다는 `user.password_change.fail`·`.ratelimited`. `user.bootstrap` 의 detail 에는 `must_change_password` 가 추가됐다.
- **범위 밖(한계):**
  - **기존 설치는 잠기지 않는다.** 마이그레이션은 기존 사용자를 false 로 둔다. 이미 설치된 관리자 계정에 강제하려면 DB 에서 직접 `must_change_password` 를 true 로 바꿔야 하고, 이를 위한 CLI 는 아직 없다.
  - **API 키(Bearer)는 대상이 아니다.** 이 강제는 웹 로그인 세션에만 적용된다. 같은 계정의 API 키로는 비밀번호 변경 전에도 API 를 쓸 수 있다.
  - 비밀번호 재설정(잊었을 때)과 복잡도 규칙(최소 길이 외)은 이 변경에 없다.
