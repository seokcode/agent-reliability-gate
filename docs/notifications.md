# 웹 알림 채널 (#323)

플랫폼 관리자가 콘솔의 **알림** 화면에 웹훅 URL 을 붙여 넣으면 Slack, Discord, Google Chat 으로 알림이 갑니다.

## 준비

- `ARG_SECRET_KEYS`(Helm: `api.secrets.secretKeys.name`)가 있어야 채널을 저장할 수 있습니다. 모델·제공사 설정과 같은 키입니다([llm-providers.md](llm-providers.md)).
- 대시보드 링크를 넣으려면 `ARG_PUBLIC_ORIGIN` 이 설정돼 있어야 합니다. 없으면 링크 없이 보냅니다.
- API 파드에서 공인 443 으로 나갈 수 있어야 합니다(차트의 `networkPolicy.externalEgressPorts` 기본값).
- DB 마이그레이션 `0022`.

## 사용

1. 알림 → 종류 선택 → 이름 → 웹훅 URL → 받을 이벤트 선택
2. **저장하고 테스트 전송**. 성공 여부와 HTTP 상태, 오류 사유가 화면에 나옵니다.

| 종류 | URL 시작 |
|---|---|
| Slack | `https://hooks.slack.com/services/` |
| Discord | `https://discord.com/api/webhooks/` (`discordapp.com` 도 가능) |
| Google Chat | `https://chat.googleapis.com/v1/spaces/` |

URL 은 암호화해 저장하고 다시 보여 주지 않습니다. 바꾸려면 새로 입력합니다.

## 지금 보내는 이벤트

| 이벤트 | 발생 시점 |
|---|---|
| `gate.fail` | API 에서 release 결정이 fail |
| `gate.not_ready` | API 에서 release 결정이 not_ready |

API 를 거치지 않고 CI 안에서만 계산한 판정은 알림이 없습니다.

## 전송 방식

- 이벤트는 `notification_outbox` 에 먼저 저장하고 API 프로세스의 백그라운드 스레드가 보냅니다. 요청 처리 중에는 보내지 않습니다.
- 실패하면 30초부터 두 배씩(최대 1시간) 늘려 가며 모두 10번 시도합니다(약 3시간). 그 뒤에는 `failed` 로 남고 자동으로 다시 보내지 않습니다.
- 같은 비교·정책의 같은 판정은 1시간에 한 번만 보냅니다.
- 전송은 최소 한 번(at-least-once)입니다. 드물게 중복될 수 있습니다.
- 테스트 전송은 한 번만 시도합니다.
- `ARG_NOTIFY_WORKER=0` 이면 전송 스레드를 끕니다(알림은 대기열에 쌓입니다).
- 보낸 행을 지우는 정리 작업은 아직 없습니다.

## 후속 작업

`arg/notify.py` 의 `EVENTS` 에 항목을 추가하고 해당 지점에서 `notify(db, event, payload, dedup_key=...)` 를 부르면 됩니다.

- 평가 Job 실패·시간 초과: `arg/api/routes.py` 에서 실행 상태를 `failed`·`timed_out` 으로 바꾸는 곳
- 가용성 실패·복구: `arg-uptime` 이 이벤트를 보낼 API(머신 인증 포함)가 필요합니다. 복구 알림은 1회만 보내야 합니다
- DB 백업 실패·26시간 초과: 클러스터 안 점검 CronJob 이 필요합니다
- 예외 승인 요청, GitHub App 처리 실패
- 프로젝트 관리자용 프로젝트별 채널(지금은 전역 채널, 플랫폼 관리자만)
