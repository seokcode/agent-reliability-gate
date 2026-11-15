"""CI 실패 원인 라벨 체계(14종)의 한 곳 정의. 검증 벤치(13종)에 `unspecified_failure` 를 더한 것이다.

주의: 케이스 파일마다 labels.json 이 '닫힌 라벨 집합'을 따로 갖는다(예: 합성 케이스 data/ci 는 8종). 이 모듈은 실제 로그 라벨링·
검증 도구가 공통으로 참조하는 체계이며, 기존 케이스 파일의 라벨 집합을 바꾸지 않는다."""
from __future__ import annotations

from .unspecified import LABEL as UNSPECIFIED

TAXONOMY: dict[str, str] = {
    "dependency_conflict": "쓰는 라이브러리·도구의 버전 충돌·불일치(lockfile, ERESOLVE, engine, go.work 요구)",
    "compile_error": "소스 코드 자체의 컴파일·타입 검사·문법 오류(코드를 고쳐야 해결)",
    "build_error": "빌드·패키징·배포 단계의 구성·도구 문제(Docker 빌드, 번들러 설정, make/cmake, helm/terraform)",
    "test_failure": "테스트가 돌았고 실패했거나 단언이 깨짐",
    "image_pull_error": "컨테이너 이미지를 받거나 해석하지 못함",
    "oom_killed": "메모리 부족으로 프로세스가 종료됨",
    "missing_secret_or_config": "시크릿·토큰·자격 증명·환경 변수·설정 값이 없거나 비었거나 만료·무효. 로그인·인증 실패(401, Bad credentials, authentication failed, invalid/expired token, npm E401, docker/ssh 로그인 거절)도 여기",
    "network_error": "네트워크 오류 전반(연결 실패·시간 초과·DNS·TLS·외부 서비스 장애·5xx). 인증·권한 사유 없이 연결·서비스 자체가 안 될 때",
    "unsupported": "그 버전·이미지·플랫폼·형식 자체가 폐기·지원 종료됨",
    "permission_denied": "자격 증명은 인정되나 권한이 없음(403, Resource not accessible by integration, insufficient scope). 자격 증명 자체가 없거나 틀리면 missing_secret_or_config",
    "not_found": "필요한 파일·경로·명령어·산출물·리소스를 찾지 못함(404 포함). 패키지·모듈은 dependency_conflict, 이미지는 image_pull_error",
    "rate_exceeded": "호출 한도·쿼터 초과(429, rate limit, quota). 401·403이나 단순 연결 불량과 다름",
    "unspecified_failure": "종료 코드·task 실패·Request failed 같은 '실패했다'는 사실만 보이고, 도구·정책이 실패 내용을 설명한 줄도 상태 코드·원인 줄도 로그에 없음(C안). 원인이 안 보이면 고위험 라벨을 추측해 붙이지 않는다",
    "other": "도구·정책·평문이 실패 내용을 설명해 원인은 보이나 위 라벨에 없음(의도적 검사 실패: 린트·서식·취약점·허용 목록 위반, 취소, CI 플랫폼 자체 실패 등. C안). 설명 없이 종료 코드뿐이면 unspecified_failure",
}
LABELS = tuple(TAXONOMY)

# 경계 문구(2026-11-15 사람 감사·패턴 집계 반영). 라벨 목록은 그대로이고 "이런 로그는 이 라벨" 기준만 모은다.
# (상황, 라벨, 수집 로그 예시 또는 '일반 예시'). 모델 프롬프트에는 쓰이지 않는다(문서·라벨링 도구용, docs/labels.md 참고).
BOUNDARIES: tuple[tuple[str, str, str], ...] = (
    ("로그인·인증 실패(401, Bad credentials, authentication failed, invalid/expired token, npm E401)", "missing_secret_or_config",
     "수집 로그: `Bad credentials - https://docs.github.com/rest`, `npm error code E401`, `unauthorized: personal access token is expired`"),
    ("인증은 되었으나 권한 부족(403, Resource not accessible, insufficient scope)", "permission_denied",
     "수집 로그: `Resource not accessible by integration`"),
    ("`Request failed`·`HTTP request failed`·`Request failed with status code N` 는 래퍼 — 뒤 상태 코드·메시지로 판단", "(뒤 원인)",
     "401→missing_secret_or_config, 403→permission_denied, 404→not_found, 429→rate_exceeded, 5xx·연결 오류→network_error"),
    ("`Request failed`·로그인 단계 실패만 있고 상태 코드·사유 줄이 없음", "unspecified_failure",
     "수집 로그: `##[error]Docker login for 'ghcr.io' failed with exit code 1`(사유 없음; 사람 감사는 other 로 봄)"),
    ("테스트 이름·debug 로그가 '401'·'unauthorized' 문자열만 언급(실패 원인이 아님)", "(실제 원인)",
     "수집 로그: `onUnauthorized replace...` 테스트 이름, `auth-jwt : http 401` debug 줄 → 이 줄로 인증 실패로 보지 않는다"),
    ("서버 쪽 debug 로그의 인증 거절(실패한 작업의 원인이 아님)", "other",
     "수집 로그: `failed to authorize request from '<ip>': missing basic auth`"),
    ("연결 불가·DNS·TLS·서비스 장애(인증·권한 사유 없음)", "network_error",
     "일반 예시: `getaddrinfo ENOTFOUND`, `connection reset by peer`, `503 Service Unavailable`"),
    ("서로 다른 에러가 여러 개 있어 로그만으로 어느 것이 실패를 일으켰는지 정할 수 없음(같은 원인의 반복·연쇄 오류는 하나로 본다), 또는 `exit code 1` 만 있음", "unspecified_failure",
     "사용자 결정(2026-11-15): 에러가 여러 개이거나 error code 1 만 발생하면 unspecified_failure. 첫 오류의 후속 오류처럼 원인이 하나로 모이면 그 원인으로 라벨. 우선순위(C안, 판단 순서도는 docs/labels.md): 도구·정책이 지적 내용을 설명하면(여러 건이어도) other, 설명 없이 서로 무관한 에러들이 원인 미상이면 unspecified_failure"),
    ("에러와 warning 이 같은 로그에 함께 있음", "(에러 우선)",
     "사용자 결정(2026-11-15): 경고(##[warning], Deprecation 등)는 원인 후보에서 제외하고 에러로 라벨한다. 에러 줄이 하나도 없고 경고뿐이면 other(원인이 안 보이면 unspecified_failure)"),
    ("[C안] 점검·정책 도구나 평문이 **실패 내용을 설명**한 줄이 있음(허용 목록 위반, 린트·서식 지적, 취약점 N건 등) 뒤에 종료 코드", "other",
     "수집 로그(v4-1063): `(not a model we ship)` / `A starter may only pin a model listed under \"ship\"...` / `##[error]Process completed with exit code 1.` → 도구가 원인을 밝혔으므로 other"),
    ("[C안] 종료 코드·래퍼 줄뿐이고 설명·상태 코드·원인 줄이 없음(앞은 명령 에코·환경 변수·성공 출력·도움말뿐)", "unspecified_failure",
     "일반 예시: `Run npm test` / `##[error]Process completed with exit code 1.`(그 사이에 실패 설명 없음)"),
    ("원인이 안 보이는데 고위험 라벨을 붙이고 싶을 때", "unspecified_failure 또는 other",
     "원인 줄이 없으면 unspecified_failure, 원인은 보이나 분류에 없으면 other. permission_denied·missing_secret_or_config 는 근거 줄이 있을 때만"),
)
assert all(b[1] in TAXONOMY or b[1].startswith("(") or " 또는 " in b[1] for b in BOUNDARIES)
assert UNSPECIFIED in TAXONOMY and len(LABELS) == 14
