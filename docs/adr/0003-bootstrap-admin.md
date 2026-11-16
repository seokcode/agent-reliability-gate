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
| "DB 에 User 0명일 때만" 생성 | **부분 충족.** 같은 식별자가 없으면 User 수와 무관하게 만든다. 다른 관리자가 이미 있어도 새 식별자면 추가된다 |
| 최초 로그인 시 claim | **다름.** 로그인 시점이 아니라 설치 시점에 계정을 만든다. 외부 IdP 로그인이 없어 claim 대상이 없다 |
| audit 강제 | **갭.** CLI 는 `audit_log` 에 쓰지 않는다. 출력 로그만 남는다 |
| env 미설정 시 fail-loud | 해당 없음. 식별자에 기본값(`admin`)이 있다 |

## 결정

1. 지금의 Job 방식을 **채택된 부트스트랩 경로**로 한다. 사람이 로그인하는 외부 IdP(OIDC)가 없는 한 "최초 로그인 claim"은 의미가 없다.
   OIDC 를 도입할 때 `ARG_BOOTSTRAP_ADMIN_SUBJECT` 기반 claim 을 다시 결정한다.
2. 이 슬라이스는 부트스트랩 코드를 바꾸지 않는다. 조직·팀 API 는 `platform_admin` 만 허용하므로(ADR-0002), 부트스트랩 관리자가 조직·팀을 만드는 첫 사용자다.
3. 갭 두 가지는 후속으로 남긴다.
   - `create-admin` 이 `audit_log` 에 `user.bootstrap` 을 기록하도록 한다(actor=`system`).
   - 운영 환경에서 "관리자가 이미 있으면 새 식별자 생성을 거부"하는 모드(`--only-if-no-admin`).

## 보안 메모

- 비밀번호 Secret 은 설치한 클러스터 사용자만 읽을 수 있다. 값은 문서·로그·커밋에 쓰지 않는다.
- 부트스트랩 관리자 비밀번호는 최초 로그인 후 바꾸는 것을 운영 문서(`docs/getting-started.md`)가 안내한다.
