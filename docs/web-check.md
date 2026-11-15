# 배포 URL 응답 헤더 점검 (`arg web-check`, 이슈 #154)

설정 파일(nginx/Apache) 규칙([pr-checklist.md](pr-checklist.md))은 **파일에 적힌 것**을 본다. 하지만 사용자가 실제로 받는 것은 프록시·CDN·인그레스를 거친 **응답**이다. 이 명령은 배포된 URL 에 GET 을 보내(페이지 1회 + 이상 입력 1회, 총 2회 이내) 같은 기준(OWASP Secure Headers Project)을 실제 응답에 적용한다. 모델 호출 없음, 외부 도구 없음.

## 사용
```bash
arg web-check https://example.com/ --out out/web.json --md out/web.md
arg web-check http://127.0.0.1:8080/ --allow-private      # 로컬 시험
```
종료 코드: 점검 완료 0(경고가 있어도 차단하지 않는다), 요청 실패 2.

## 보는 것
| 규칙 | 심각도 | 내용 |
|---|---|---|
| `web_headers_core` | warn | Content-Security-Policy, X-Content-Type-Options(값이 `nosniff`), Referrer-Policy, 프레임 삽입 방어(X-Frame-Options 또는 CSP `frame-ancestors`) |
| `web_headers_hsts` | warn / info | **HTTPS 응답에서만**: Strict-Transport-Security 없음(warn), max-age 없음(warn), 180일 미만(info, 제안 기준) |
| `web_headers_extra` | info | Permissions-Policy, Cross-Origin-Opener/Resource/Embedder-Policy |
| `web_headers_deprecated` | info | Feature-Policy, Expect-CT, Public-Key-Pins, X-XSS-Protection |
| `web_info_leak` | info | `Server`/`X-Powered-By` 가 버전 번호를 알려 줌 |
| `web_cookie_flags` | warn | Set-Cookie 에 Secure(HTTPS 일 때)·HttpOnly·SameSite 없음 |
| `web_https` | warn | HTTPS 가 아니고 HTTPS 로 리디렉션도 없음 |

| `web_error_leak` | warn / info | **이상 입력 요청**(작은따옴표·널 문자 쿼리)의 응답에 스택 트레이스·SQL 오류·디버그 화면 노출(A10, warn). 본문 노출 없이 5xx 만이면 info |
| `web_sri_missing` | warn | 응답 HTML 의 다른 출처 `<script src>`·`<link rel=stylesheet>` 에 `integrity` 없음(A08) |
| `web_mixed_content` | warn | HTTPS 페이지가 `http://` 스크립트를 불러옴(A04 일부) |
| `web_password_over_http` | warn | 비밀번호 입력란이 HTTPS 가 아닌 페이지에 있음(A04 일부, 루프백 주소 제외) |

## 안전
- **완화(11/14)**: 이전에는 'GET 1회·본문 안 읽음'이었다. 지금은 ① 본문을 256KiB 상한 안에서 읽고(텍스트 계열만) ② 같은 경로에 이상 입력 GET 1회를 더 보낸다(총 2회 이내, 이상 입력 요청은 리디렉션을 따라가지 않음). 끄려면 `--no-probe`(요청 1회로 돌아감). 그래도 로그인·쓰기·반복 요청은 하지 않는 수동 점검이다. 능동 점검은 [web-probe.md](web-probe.md).
- 이 도구는 **지정한 URL 로 요청을 보내는 도구**라 남용될 수 있다. 그래서 http/https 만 허용, 요청 최대 2회, 리디렉션 3회까지(매번 같은 검사), 타임아웃 10초.
- **공인 주소가 아니면 기본 차단**한다: 사설·루프백·링크로컬(클라우드 메타데이터 169.254.169.254 포함)·CGNAT(100.64/10)·IPv4-mapped IPv6(`::ffff:10.0.0.1`)·예약 대역. CI 러너가 내부망을 긁는 수단이 되지 않게 하려는 것이다. 로컬 시험만 `--allow-private`.
- **DNS rebinding 방어(#182)**: 이름을 한 번 해석해 모든 주소를 검사하고, **검사한 그 IP 로 접속**한다(Host 헤더·TLS SNI·인증서 검증은 원래 호스트 이름 그대로). 리디렉션마다 다시 해석·검사·고정한다. 가짜 리졸버로 '첫 해석은 허용 주소, 두 번째는 다른 주소' 시나리오를 시험한다(`tests/test_netpin.py`).

## 실제로 돌려 본 것 (11/3)
우리 `arg-web:dev` 이미지를 로컬에서 띄워 점검했다. 판정 WARN: CSP 없음, 프레임 삽입 방어 없음, HTTP 응답(로컬이라 정상), Permissions-Policy·COOP/CORP/COEP 없음(info), `Server: nginx/1.29.8` 버전 노출(info). **설정 파일 규칙이 지적한 CSP·프레임 방어 부재와 실제 응답이 일치**했고, nosniff·Referrer-Policy 는 응답에 있었다. 배포 환경(인그레스 뒤)에서는 다를 수 있어 배포 URL 로 다시 돌려야 한다 — 아직 하지 않았다.

## 한계
- 헤더 **존재·형식**만 본다. CSP 정책이 실제로 안전한지, 앱에 XSS 가 있는지는 판단하지 않는다(T3 영역).
- 요청 최대 2회, 한 경로(보통 `/`). 이상 입력 한 번에 오류를 내지 않는 앱의 오류 노출은 못 잡는다(미탐). SRI·혼합 콘텐츠는 HTML 정규식이라 동적 삽입 스크립트는 못 본다. 경로별·인증 후 응답이 다르면 보지 못한다. HSTS 180일 기준은 제안값이다.
- HTTPS 인증서 검증은 파이썬 기본 검증에 맡긴다(실패하면 요청 실패로 나온다). 인증서 만료·약한 암호는 따로 보지 않는다.
