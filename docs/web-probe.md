# 웹 점검 3종: 정답 생성기 · `arg web-check` 확장 · `arg web-probe`

범위: OWASP Top 10:2025 중 **A06·A09 제외**. 기준은 "변경 전후로 규칙만으로 판정할 수 있는가" — 모델 호출 없음.

| 도구 | 성격 | 다루는 항목 |
|---|---|---|
| `arg web-check` ([web-check.md](web-check.md)) | 수동 점검. 요청 최대 2회 | A02 헤더, A10 스택 트레이스 노출, A08 SRI, A04 일부(혼합 콘텐츠·HTTP 비밀번호 폼) |
| `arg web-probe` | **능동 점검, 허가 필요** | A01 보호 경로, A05 입력 반사, A07 로그인 시도 제한 |
| `arg web-lab` / `arg.gen.weblab` | 정답을 아는 연습 앱 + 정답표 | 위 6가지를 심고/안 심은 앱 — 점검 규칙의 재현율·오탐을 잰다 |

## 안전 규칙 (코드가 강제)
1. **허가받은 대상에만.** `arg web-probe` 는 허가 확인 없이는 요청을 하나도 보내지 않는다.
   - 사설·루프백 주소: `--allowlist` 파일에 항목이 있거나 `--i-own-this-target`.
   - **공개 주소**: 허용 목록 항목 **그리고** `--allow-public` 이 모두 있어야 한다. `--i-own-this-target` 만으로는 거부.
2. 허용 목록(JSON) — 대상별 소유·허가 문구를 요구한다:
   ```json
   {"targets": [{"host": "127.0.0.1", "port": 8080, "owner": "우리 팀(소유자·허가 주체)",
                 "confirmation": "I own this target or have written authorization to test it", "expires": "2026-12-31"}]}
   ```
   `owner` 필수, `confirmation` 은 위 문구와 정확히 일치, `port` 생략 시 모든 포트, `expires`(선택)가 지났으면 거부.
3. **점검할 경로는 사용자가 지정**한다(`--protected-path`, `--reflect-path`+`--reflect-param`, `--login-path`). 아무것도 안 주면 요청 0회로 종료 — 경로 탐색·퍼징 없음.
4. 요청 총 상한(기본 20, 최대 50), 요청 간격(기본 0.5초), 로그인 시도 최대 10번, 리디렉션 따라가지 않음, 타임아웃. 계획한 요청 수가 상한을 넘으면 시작 전에 거부.
5. 로그인 점검은 **존재하지 않는 계정 하나**에 틀린 비밀번호만 보낸다. 실제 계정 추측·자격 증명 대입이 아니다. 제한(429/423/Retry-After/잠금 문구)이 보이면 즉시 멈춘다.
6. 연습 앱은 `127.0.0.1` 에만 바인딩한다(코드에 고정). 외부 사이트로는 어떤 요청도 보내지 않는 것이 기본 동작이고, 이 저장소의 테스트도 루프백만 쓴다.

## 사용
```bash
arg web-lab --seed 7 --variant mixed                       # 연습 앱 + 정답표(JSON) 출력, 127.0.0.1 에 띄움
arg web-check http://127.0.0.1:PORT/ --allow-private
arg web-probe http://127.0.0.1:PORT/ --i-own-this-target --protected-path /admin \
    --reflect-path /search --reflect-param q --login-path /login --out out/probe.json --md out/probe.md
arg web-probe https://staging.example.com/ --allowlist allow.json --allow-public --protected-path /admin
```
종료 코드: 점검 완료 0(경고가 있어도 차단하지 않음), 허가 거부·인자 오류·요청 실패 2.

## 정답표 대조 결과 (테스트가 매번 계산)
연습 앱 30시드(mixed) × 6종 취약점: **재현율 1.00, 오탐 0** (TP 103 / FN 0 / FP 0 / TN 77; `tests/test_webprobe.py::test_combined_webcheck_and_probe_recall_and_false_positives`).
**주의:** 연습 앱은 우리가 만든 단순 패턴이라 100% 가 나오는 것이 당연하다. 이는 "규칙이 의도대로 동작하고 회귀하지 않는다"는 시험이지 실제 앱을 다 잡는다는 보증이 아니다.

## 한계
- 접근 제어: 인증 없이 200 이 오면 실패로 본다. 공개 페이지를 보호 경로로 지정하면 오탐. 로그인 페이지(비밀번호 입력란)로 200 이 오는 경우는 정상으로 본다.
- 반사: HTML 에서 꺾쇠가 그대로 돌아오는지만 본다. 저장형·DOM XSS·JS 문맥은 못 본다. JSON 응답은 제외.
- 시도 제한: N번 안에 제한 신호가 없으면 경고. N번 뒤에 걸리는 제한은 미탐, IP별·계정별 제한 구분 불가.
- 이상 입력 요청 한 번에 오류를 안 내는 앱의 스택 트레이스 노출은 미탐. SRI·혼합 콘텐츠는 HTML 정규식이라 동적 삽입 스크립트는 못 본다.
- DNS rebinding(점검 도중 주소가 바뀜)은 막지 못한다. 연습 앱은 실제 프레임워크·WAF·인증 흐름을 흉내 내지 못한다.
