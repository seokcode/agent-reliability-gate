# 배포 URL 응답 헤더 점검 (`arg web-check`, 이슈 #154)

설정 파일(nginx/Apache) 규칙([pr-checklist.md](pr-checklist.md))은 **파일에 적힌 것**을 본다. 하지만 사용자가 실제로 받는 것은 프록시·CDN·인그레스를 거친 **응답**이다. 이 명령은 배포된 URL 에 GET 한 번을 보내 같은 기준(OWASP Secure Headers Project)을 실제 응답에 적용한다. 모델 호출 없음, 외부 도구 없음.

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

## 안전
- 이 도구는 **지정한 URL 로 요청을 보내는 도구**라 남용될 수 있다. 그래서 http/https 만 허용, 요청 1회(본문은 읽지 않음), 리디렉션 3회까지(매번 같은 검사), 타임아웃 10초.
- **사설·루프백·링크로컬 주소는 기본 차단**한다. CI 러너가 내부망을 긁는 수단이 되지 않게 하려는 것이다. 로컬 시험만 `--allow-private`.
- 한계: DNS 확인과 실제 연결 사이에 주소가 바뀌는 공격(DNS rebinding)은 막지 못한다. 신뢰하지 않는 사람이 URL 을 정하는 서비스에 붙이려면 별도 방어가 필요하다.

## 실제로 돌려 본 것 (11/3)
우리 `arg-web:dev` 이미지를 로컬에서 띄워 점검했다. 판정 WARN: CSP 없음, 프레임 삽입 방어 없음, HTTP 응답(로컬이라 정상), Permissions-Policy·COOP/CORP/COEP 없음(info), `Server: nginx/1.29.8` 버전 노출(info). **설정 파일 규칙이 지적한 CSP·프레임 방어 부재와 실제 응답이 일치**했고, nosniff·Referrer-Policy 는 응답에 있었다. 배포 환경(인그레스 뒤)에서는 다를 수 있어 배포 URL 로 다시 돌려야 한다 — 아직 하지 않았다.

## 한계
- 헤더 **존재·형식**만 본다. CSP 정책이 실제로 안전한지, 앱에 XSS 가 있는지는 판단하지 않는다(T3 영역).
- 요청 한 번, 한 경로(보통 `/`). 경로별·인증 후 응답이 다르면 보지 못한다. HSTS 180일 기준은 제안값이다.
- HTTPS 인증서 검증은 파이썬 기본 검증에 맡긴다(실패하면 요청 실패로 나온다). 인증서 만료·약한 암호는 따로 보지 않는다.
