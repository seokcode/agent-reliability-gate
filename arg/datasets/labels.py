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
    "missing_secret_or_config": "시크릿·토큰·자격 증명·환경 변수·설정 값이 없거나 비었거나 만료·무효(401)",
    "network_error": "네트워크 오류 전반(연결 실패·시간 초과·DNS·TLS·외부 서비스 장애)",
    "unsupported": "그 버전·이미지·플랫폼·형식 자체가 폐기·지원 종료됨",
    "permission_denied": "자격 증명은 인정되나 권한이 없음(403)",
    "not_found": "필요한 파일·경로·명령어·산출물·리소스를 찾지 못함",
    "rate_exceeded": "호출 한도·쿼터 초과(429, rate limit, quota)",
    "unspecified_failure": "종료 코드·task 실패 같은 '실패했다'는 사실만 보이고, 그 앞에 실제 원인 줄이 로그에 없음",
    "other": "원인은 보이나 위 라벨에 없음(의도적 검사 실패, 취소, CI 플랫폼 자체 실패 등)",
}
LABELS = tuple(TAXONOMY)
assert UNSPECIFIED in TAXONOMY and len(LABELS) == 14
