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
우리 `arg-web:dev` 이미지를 로컬에서 띄워 점검했다. 판정 WARN: CSP 없음, 프레임 삽입 방어 없음, HTTP 응답(로컬이라 정상), Permissions-Policy·COOP/CORP/COEP 없음(info), `Server: nginx/1.29.8` 버전 노출(info). **설정 파일 규칙이 지적한 CSP·프레임 방어 부재와 실제 응답이 일치**했고, nosniff·Referrer-Policy 는 응답에 있었다. 배포 환경(인그레스 뒤)의 실측은 아래 '배포 URL 실측'에 있다.

## 배포 URL 실측 (2026-11-16, #173)
대상은 우리 Zadara 배포 `https://121.78.39.187.nip.io`(저장소 변수 `ARG_API_URL` 와 같은 값, 읽기 전용 점검). 실행: `python -m arg.cli web-check https://121.78.39.187.nip.io --out out/web.json --md out/web.md`, 0.26초, 요청 2회, 종료 코드 0.

**판정 PASS** (상태 200, HTTPS, 리디렉션 없음). 지적은 info 1건: `Cross-Origin-Embedder-Policy` 없음. 응답 헤더 실측(`curl -I`, Set-Cookie 없음):

| 헤더 | 실측 값 | 어디서 붙나 | OWASP 권장 | 비교 |
|---|---|---|---|---|
| Content-Security-Policy | `default-src 'self'; script-src 'self'; … object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'` | 웹 이미지 nginx | `default-src 'self'; form-action 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; upgrade-insecure-requests` | 같거나 더 엄격. `upgrade-insecure-requests` 는 없음(HTTPS 전용이라 영향 작음) |
| Strict-Transport-Security | `max-age=31536000` | Traefik Middleware | `max-age=63072000; includeSubDomains` (cheat sheet 는 `; preload` 추가) | **다름**: 기간 1년, `includeSubDomains` 없음. 의도적: nip.io 는 공유 도메인이라 하위 도메인 전체에 걸지 않는다(`security-headers.yaml` 주석) |
| X-Content-Type-Options | `nosniff` | nginx/Traefik | `nosniff` | 같음 |
| X-Frame-Options | `DENY` | Traefik `frameDeny` | `deny` | 같음 |
| Referrer-Policy | `strict-origin-when-cross-origin` | Traefik(nginx 의 `no-referrer` 를 덮음) | 프로젝트 데이터: `no-referrer`, cheat sheet: `strict-origin-when-cross-origin` | 두 OWASP 출처가 서로 다름. cheat sheet 와 같음 |
| Permissions-Policy | `camera=(), microphone=(), geolocation=(), payment=()` | Traefik | 프로젝트 데이터는 기능 약 30개 비활성, cheat sheet 예시는 `geolocation=(), camera=(), microphone=()` | cheat sheet 예시 이상. 프로젝트 목록보다는 짧음 |
| Cross-Origin-Opener-Policy | `same-origin` | nginx | `same-origin` | 같음 |
| Cross-Origin-Resource-Policy | `same-origin` | nginx | 프로젝트 `same-origin`, cheat sheet `same-site` | 프로젝트 데이터와 같음(cheat sheet 보다 엄격) |
| Cross-Origin-Embedder-Policy | **없음** | — | `require-corp` | **보내지 않음**(web-check info). cheat sheet 도 '교차 출처 리소스가 막힐 수 있다'고 경고. Swagger `/docs` 가 CDN 을 쓰므로 켜기 전에 시험이 필요 |
| Cache-Control | `no-cache` | nginx | 프로젝트 `no-store, max-age=0` | 다름. 이 응답은 정적 SPA 진입 HTML 이라 민감하지 않다. API 응답의 값은 이번에 보지 않았다 |
| Content-Type | `text/html` (charset 없음) | nginx | cheat sheet `text/html; charset=UTF-8` | **다름**: charset 없음. `web-check` 는 이 항목을 보지 않는다(아래 후속) |
| X-DNS-Prefetch-Control | 없음 | — | `off` | 보내지 않음. cheat sheet 자체가 '비표준, 의존하지 말라'고 함 |
| X-Permitted-Cross-Domain-Policies | 없음 | — | `none` | 보내지 않음(Flash/PDF 정책 파일용 레거시) |
| Clear-Site-Data | 없음 | — | `"cache","cookies","storage"` | 로그아웃 응답용이라 `/` 에는 해당 없음 |
| Server | 없음 | Traefik `Server: ""` | 제거 | 같음(예전 `nginx/1.29.8` 노출이 사라짐) |
| X-Powered-By, X-XSS-Protection, Expect-CT, Public-Key-Pins | 없음 | — | 보내지 않거나 `0` | 같음 |

`deploy/providers/zadara/tls/security-headers.yaml` 과의 대조: Middleware 가 선언한 값(HSTS 31536000, frameDeny, nosniff, `strict-origin-when-cross-origin`, Permissions-Policy 4개, `Server: ""`)이 응답에 그대로 나타났다. CSP·COOP·CORP 는 파일 주석대로 nginx 에서 온다. 어긋난 곳은 없다.

**출처와 한계.** 대조 기준: ① OWASP Cheat Sheet Series, HTTP Headers Cheat Sheet — https://cheatsheetseries.owasp.org/cheatsheets/HTTP_Headers_Cheat_Sheet.html (2026-11-16 열람), ② OWASP Secure Headers Project 의 권장 값 — 프로젝트 페이지 https://owasp.org/www-project-secure-headers/ 는 스크립트로 그려져 본문을 받을 수 없어, 같은 프로젝트 저장소가 페이지용으로 배포하는 `ci/headers_add.json`·`ci/headers_remove.json`(github.com/OWASP/www-project-secure-headers, 파일 갱신 시각 2026-10-18, 2026-11-16 열람)을 원문으로 썼다. 측정한 것은 `/` 한 경로뿐이다(`/docs`, API 경로, 오류 응답의 헤더는 보지 않았다).

**후속 후보(이 PR 에서 만들지 않음).** (1) `web-check` 에 `Content-Type` charset 누락 점검을 추가할지 결정(현재는 보지 않음). (2) 오류 응답·API 경로의 헤더(nginx `add_header` 는 `always` 가 없으면 4xx/5xx 에 붙지 않는다고 cheat sheet 가 경고) 측정.

## CI 에서 어디에 두나 (#173 결정)
**배포 후 운영 URL 에 수동 실행한다. PR 에서는 돌리지 않는다.**
- 점검 대상이 PR 의 코드가 아니라 인그레스·프록시를 거친 **배포 응답**이다. PR 시점에는 그 응답이 아직 없다(병합·배포 뒤에야 바뀐다). 설정 파일 변경은 PR 에서 `arg pr-check` 의 웹 하드닝 규칙이 이미 본다.
- PR 마다 공개 URL 에 요청을 보내면 PR 과 무관한 결과가 코멘트에 붙고, 운영 서버에 불필요한 요청이 생긴다. fork PR 은 저장소 변수도 읽지 못한다.
- 그래서 `.github/workflows/arg-web-check.yml` 은 `workflow_dispatch` 전용이다. 기본 대상은 저장소 변수 `ARG_API_URL`, 입력 `url` 로 바꿀 수 있고, 결과는 job summary 와 artifact 로 남는다. 배포 직후 사람이 한 번 누르는 것이 기본 사용법이며, 자동으로 배포 뒤에 잇는 것(배포 워크플로의 마지막 단계로 호출)은 배포 워크플로가 안정된 뒤의 선택이다. 경고가 있어도 종료 코드는 0 이라 배포를 막지 않는다.
- 운영 대상 러너가 공인 주소를 요청하므로 `--allow-private` 는 쓰지 않는다.

## 한계
- 헤더 **존재·형식**만 본다. CSP 정책이 실제로 안전한지, 앱에 XSS 가 있는지는 판단하지 않는다(T3 영역).
- 요청 최대 2회, 한 경로(보통 `/`). 이상 입력 한 번에 오류를 내지 않는 앱의 오류 노출은 못 잡는다(미탐). SRI·혼합 콘텐츠는 HTML 정규식이라 동적 삽입 스크립트는 못 본다. 경로별·인증 후 응답이 다르면 보지 못한다. HSTS 180일 기준은 제안값이다.
- HTTPS 인증서 검증은 파이썬 기본 검증에 맡긴다(실패하면 요청 실패로 나온다). 인증서 만료·약한 암호는 따로 보지 않는다.
