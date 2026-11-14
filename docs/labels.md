# CI 실패 원인 라벨 체계 (14종)

실제 CI 실패 로그를 라벨링·검증할 때 쓰는 체계다(코드: `arg/datasets/labels.py`). 케이스 파일마다 `labels.json` 이 닫힌 라벨 집합을 따로 갖는 점은 그대로이며, 이 문서는 실제 로그 검증 도구가 공통으로 쓰는 체계를 정의한다.

| 라벨 | 뜻 |
|---|---|
| dependency_conflict | 쓰는 라이브러리·도구의 버전 충돌·불일치 |
| compile_error | 소스 코드 자체의 컴파일·타입 검사·문법 오류 |
| build_error | 빌드·패키징·배포 단계의 구성·도구 문제 |
| test_failure | 테스트가 돌았고 실패 |
| image_pull_error | 컨테이너 이미지를 받거나 해석하지 못함 |
| oom_killed | 메모리 부족으로 종료 |
| missing_secret_or_config | 시크릿·토큰·환경 변수·설정 값이 없거나 비었거나 만료·무효(401) |
| network_error | 연결 실패·시간 초과·DNS·TLS·외부 서비스 장애 |
| unsupported | 버전·이미지·플랫폼·형식 자체가 폐기·지원 종료 |
| permission_denied | 자격 증명은 인정되나 권한이 없음(403) |
| not_found | 파일·경로·명령어·산출물·리소스를 찾지 못함 |
| rate_exceeded | 호출 한도·쿼터 초과 |
| **unspecified_failure** | 종료 코드·task 실패만 보이고 **그 앞에 원인 줄이 로그에 없음** |
| other | 원인은 보이나 위 라벨에 없음 |

## unspecified_failure 와 other, 다른 라벨의 구분

- `##[error]Process completed with exit code 1.`, npm 도움말만 찍고 종료, Gradle `Execution failed for task`, `make: *** Error 1`, `Task failed` 처럼 **실패했다는 사실만** 있고 앞에 설명이 없으면 `unspecified_failure`.
- 같은 래퍼 앞에 원인 줄이 있으면 **그 원인 라벨**이다(`npm error code ERESOLVE` → dependency_conflict, 테스트 실패 출력 → test_failure, 403 → permission_denied). Gradle task 실패 뒤에 테스트 실패 출력이 있으면 test_failure.
- 원인은 보이는데 분류에 없으면 `other`(서식·린트처럼 의도적으로 실패하는 검사, 취소, CI 플랫폼 자체 실패).
- 이유: "원인을 모른다"와 "원인은 알지만 분류에 없다"는 대응이 다르다. 앞의 것은 로그를 더 수집해야 하고(원인 줄이 잘렸는지 확인), 뒤의 것은 라벨 체계를 넓힐 후보다.

## 후보 탐지 규칙

`arg/datasets/unspecified.py` 의 `classify(log)` 는 모델 없이 후보를 고른다: 래퍼 줄(종료 코드·task 실패)이 있고, 환경 블록·단계 표시·경고를 뺀 나머지 줄에 원인으로 읽히는 줄(오류·실패 단어, 오류 코드, 스택 프레임, 래퍼가 아닌 `##[error]`)이 없을 때 후보다. 보수적 규칙이라 원인 줄이 있는 로그를 후보로 올리지 않는 쪽으로 만들었고, 최종 라벨은 사람 또는 모델 합의로 확정한다. 합의 결과는 `cloud_bro_4/reports/07_unspecified_failure_라벨과_고위험_세트.md` 참고.

## 아직 반영하지 않은 것
- `router.human_priority` 의 `predicted_other` 가중치처럼 "정보가 적은 예측"을 우선 검토하는 신호에 `unspecified_failure` 를 추가하는 일(가중치는 실제 로그 536건으로 맞춘 값이라 새 라벨로 다시 맞춘 뒤에 넣는다).
- 합성 케이스(`data/ci`)의 8종 라벨 집합과 `arg/datasets/build_real.py` 의 라벨 목록.
