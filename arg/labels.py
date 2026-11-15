"""CI/CD 실패 원인 라벨 체계(#202). 라벨 이름과 정의·경계의 단일 출처다.

왜 있나: 정확도(correctness)는 모델이 낸 라벨이 사례의 정답 라벨(또는 accept)과 같은지로 계산한다. 그래서 라벨 집합과 정의가 곧 채점 기준이다.
`labels.json` 은 데이터셋마다 닫힌 집합을 정하고, 이 모듈은 현재 합의된 전체 체계와 사람이 읽는 정의를 한곳에 둔다.

구성: 팀 기준 8종(CORE, 이 중 network_timeout 은 network_error 로 일반화) + 2026-11-13 사용자 결정으로 더한 5종(unsupported·build_error·not_found·rate_exceeded·other).
- unsupported: 버전·이미지·플랫폼·형식 자체가 폐기·지원 종료(deprecated, end-of-life)라 쓸 수 없다.
- build_error: 코드 오류가 아니라 빌드·패키징·배포 파이프라인 구성·도구의 실패. compile_error 는 소스 코드 자체의 컴파일·타입 검사 실패.
- not_found: 파일·디렉터리·명령어·실행 파일·산출물·리소스를 못 찾음.
- rate_exceeded: 호출 한도·쿼터 초과(429 등).
이 5종은 모델 프롬프트에 정의를 넣어 측정한 뒤 정식 도입한다(아직 측정 전). 채점 대상 데이터셋의 labels.json 에 등록해야 정답·accept 에 쓸 수 있다."""
from __future__ import annotations

CORE = ["dependency_conflict", "compile_error", "test_failure", "image_pull_error", "oom_killed",
        "missing_secret_or_config", "network_error", "permission_denied"]
LEGACY = {"network_timeout": "network_error"}   # 예전 이름. 일반화(2026-11-13): 시간 초과뿐 아니라 연결 실패·DNS·TLS 등 네트워크 오류 전반
ADDED = ["unsupported", "build_error", "not_found", "rate_exceeded", "other", "unspecified_failure"]   # unspecified_failure: #214, 정의는 arg/datasets/labels.py·docs/labels.md(C안)가 단일 출처
ALL = CORE + ADDED

DEFINITIONS = {
    "dependency_conflict": "프로젝트가 쓰는 라이브러리·도구의 버전이 다른 것과 충돌하거나 요구를 만족하지 못함(lockfile, ERESOLVE, engine node, go.work 요구)",
    "compile_error": "소스 코드 자체가 컴파일·타입 검사·문법 검사에서 실패(tsc TS2307, rustc, javac, go build 의 코드 오류). 코드를 고쳐야 해결",
    "build_error": "빌드·패키징·배포 파이프라인 단계가 구성·도구 문제로 실패(Docker 빌드 단계, 번들러·webpack·vite 설정, make/cmake, wheel 빌드, 빌드 스크립트, helm/terraform 단계)",
    "test_failure": "테스트가 돌았고 단언이 실패",
    "image_pull_error": "컨테이너 이미지를 받거나 해석하지 못함",
    "oom_killed": "메모리 부족으로 프로세스가 종료됨",
    "missing_secret_or_config": "필요한 시크릿·토큰·자격 증명·환경 변수·설정 값이 없거나 비었거나 만료·무효(401, Bad credentials)",
    "network_error": "네트워크 오류 전반(연결 실패·시간 초과·DNS 해석 실패·TLS 오류·연결 끊김·외부 서비스 장애)",
    "unsupported": "버전·이미지·플랫폼·형식 자체가 폐기·지원 종료(Ubuntu 26.04에 파이썬 3.8 없음, deprecated 이미지 형식, unsupported media type)",
    "permission_denied": "자격 증명은 인정되나 권한이 없음(403, Resource not accessible, insufficient scopes)",
    "not_found": "필요한 파일·디렉터리·명령어·실행 파일·산출물·리소스를 못 찾음(ENOENT, No such file or directory, command not found, artifact not found)",
    "rate_exceeded": "호출 한도·쿼터 초과(429 Too Many Requests, API rate limit exceeded, Docker Hub pull rate limit, quota exceeded)",
    "other": "원인(실패한 단계·이유)은 보이나 위에 없음, 검사 도구가 실패 내용을 설명하며 의도적으로 실패(서식·린트·취약점·정책)",
    "unspecified_failure": "원인이 안 보임: 종료 코드·task 실패 같은 래퍼 줄뿐이고 실패한 단계의 원인 설명이 없음(`##[error]Process completed with exit code 1.` 만 있는 경우 등)",
}

# 겹칠 때의 우선 규칙(사람이 라벨을 정하거나 프롬프트를 쓸 때 같은 기준을 쓰기 위한 것)
BOUNDARIES = [
    "패키지·모듈을 해석하지 못함 → dependency_conflict (not_found 아님)",
    "컨테이너 이미지를 못 찾거나 못 받음 → image_pull_error (not_found 아님)",
    "버전·이미지가 폐기·지원 종료라 없음 → unsupported (not_found 아님)",
    "환경 변수·시크릿·자격 증명이 없음 → missing_secret_or_config (not_found 아님)",
    "자격 증명 없음·틀림(401) → missing_secret_or_config, 인정되나 권한 부족(403) → permission_denied",
    "호출 한도 때문에 서비스가 거절(429) → rate_exceeded, 연결 실패·시간 초과·DNS 오류 → network_error",
    "테스트 단언 실패 → test_failure, 코드가 컴파일 안 됨 → compile_error, 빌드 구성·도구 실패 → build_error",
    "경고(warning, DeprecationWarning, 러너의 'Node 20 is being deprecated')는 오류가 아니다. 실패를 일으킨 줄로 판단한다",
]


def validate_labels(labels) -> list[str]:
    """데이터셋 labels.json 의 라벨 중 체계에 없는 이름을 돌려준다(오타 방지)."""
    return [l for l in labels if l not in ALL]


def normalize(label: str) -> str:
    """예전 이름(network_timeout)을 현재 이름으로 바꾼다. 재채점·통계에서 옛 응답을 합칠 때 쓴다."""
    return LEGACY.get(label, label)
