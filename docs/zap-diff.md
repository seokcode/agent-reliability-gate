# `arg zap-diff` — OWASP ZAP 보고서 변화 판정 (프로토타입)

## 한 줄 설명
ZAP 이 낸 JSON 보고서 두 개(PR 전 `base`, PR 후 `head`)를 비교해, **PR 이 만든 새 웹 취약점 지적**이 있으면 막는다. ZAP 은 ARG 에 포함되지 않는 외부 도구이고 ARG 는 판정만 한다(`arg scan-compare` 가 Trivy 보고서를 읽는 것과 같은 구조).

## 왜 필요한가
`arg web-check`·`arg web-probe` 는 설정·노출 경로를 보는 얇은 점검이다. 실제 연습 앱(Juice Shop·DVWA)에서 알려진 취약점을 거의 못 잡았다. 탐지 범위는 ZAP 같은 성숙한 도구가 훨씬 넓다. 그래서 탐지는 ZAP 에 맡기고, ARG 는 "변경 전후 무엇이 새로 생겼는가"만 판정한다.

## 사용법
```bash
# 1) ZAP 으로 base/head 를 같은 설정으로 점검(Automation Framework 의 report 잡, template: traditional-json)
# 2) 비교
arg zap-diff out/zap_base.json out/zap_head.json --out out/zap_diff.json --md out/zap_diff.md
```
- `--fail-on HIGH`(기본)·`--warn-on MEDIUM`(기본): 이 위험도 이상의 **새** 지적이면 FAIL/WARN. 종료 코드: pass·warn=0, fail·not_ready=1, 오류=2.
- `--min-confidence LOW|MEDIUM|HIGH`: 이 신뢰도 미만 지적은 세지 않는다(잡음 필터).
- `--ignore-file ignore.json`: `{"ignore":[{"id":"10096","reason":"사유(필수)","expires":"2027-01-01"}]}`. **사유가 필수**이고 만료되면 다시 센다. `--ignore ID` 는 급할 때 쓰는 줄임 형식.
- `--allow-drift`: ZAP 버전·대상·점검 범위 불일치를 차단 사유로 보지 않고 주의로만 표시.

## 판정 규칙
| 상황 | 판정 |
|---|---|
| `--fail-on` 이상의 새 지적 | `fail` |
| `--warn-on` 이상의 새 지적 | `warn` |
| 새 지적 없음(기존 결함·낮은 위험만) | `pass` |
| ZAP 버전 다름, 점검 대상 다름, head 의 발견 endpoint 수가 base 의 70% 미만, 결과 없음 | `not_ready`(덜 봤을 수 있어 통과시키지 않는다) |

- **같은 지적인지**는 (ZAP 규칙 id, 대상, 메서드, 경로, 파라미터 이름)으로 본다. 경로의 숫자·UUID 는 `{id}` 로, 쿼리는 값을 버리고 이름만 쓴다(공격 문자열이 키에 섞이면 같은 문제가 매번 "새 지적"이 된다).
- head 의 발견 endpoint 수가 base 보다 30% 넘게 많으면(점검 범위가 달라짐) 차단하지는 않고 "새 지적 일부는 더 많이 본 결과일 수 있다"는 주의를 붙인다. 2026-11-15 실측: 같은 앱을 수동 점검(93개)과 능동 점검(145개)으로 비교하면 새 지적 16건이 나왔지만 모두 범위 차이였다.
- 이미 있던 지적("기존 결함")은 PR 책임이 아니므로 개수만 표로 보여 준다.
- 증거(응답 본문 조각)와 공격 문자열은 보관·출력하지 않는다.

## 한계
- 입력은 ZAP `traditional-json` 하나. 점검 깊이(수동만/능동, spider 시간)가 다르면 건수가 달라지므로 base·head 를 **같은 설정으로** 돌려야 한다. 이 모듈은 endpoint 수 비교와 버전·대상 일치만 확인한다.
- ZAP 은 앱 고유 지식(어느 경로가 인증이 있어야 하는지, 로그인 시도 제한)을 모른다. 그 영역은 `arg web-probe` 의 몫이다.
- 능동 점검은 **허가받은 대상(소유한 앱·연습 앱)에만** 해야 한다. 이 명령은 점검을 실행하지 않고 보고서만 읽는다.
- 프로토타입: CI 연동(ZAP 실행 자동화)과 ARG 정책 파일 연동은 아직 없다.
