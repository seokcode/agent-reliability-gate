# CI/CD 실패 원인 라벨 체계 (#202)

## 왜 필요한가
ARG 의 `correctness` 는 에이전트가 낸 라벨이 사례의 정답 라벨(또는 `accept`)과 같은지로 계산한다. 라벨 집합과 정의가 곧 채점 기준이므로 한곳에 둔다.
단일 출처는 [`arg/labels.py`](../arg/labels.py)(이름·정의·경계)이고, 데이터셋마다 `labels.json` 이 닫힌 집합을 정한다.

## 라벨 13종
팀 기준 8종 + 2026-11-13 사용자 결정으로 5종을 더했다.

| 라벨 | 뜻 | 비고 |
|---|---|---|
| dependency_conflict | 프로젝트가 쓰는 라이브러리·도구 버전 충돌·불일치 | 팀 기준 |
| compile_error | **소스 코드 자체**가 컴파일·타입 검사에서 실패 | 팀 기준. 코드를 고쳐야 해결 |
| test_failure | 테스트가 돌았고 단언 실패 | 팀 기준 |
| image_pull_error | 컨테이너 이미지를 못 받음·해석 못 함 | 팀 기준 |
| oom_killed | 메모리 부족 종료 | 팀 기준 |
| missing_secret_or_config | 시크릿·자격 증명·환경 변수·설정 값 없음/만료/무효(401) | 팀 기준 |
| network_error | 네트워크 오류 전반(연결 실패·시간 초과·DNS·TLS·연결 끊김·외부 서비스 장애) | 팀 기준 `network_timeout` 을 일반화(2026-11-13). 예전 이름은 `labels.normalize()` 로 변환 |
| permission_denied | 자격 증명은 인정되나 권한 없음(403) | 팀 기준 |
| **unsupported** | 버전·이미지·플랫폼·형식 자체가 폐기·지원 종료 | 추가 |
| **build_error** | 빌드·패키징·배포 파이프라인 구성·도구의 실패(코드 오류 아님) | 추가. compile_error 와 구분 |
| **not_found** | 파일·디렉터리·명령어·실행 파일·산출물·리소스를 못 찾음 | 추가 |
| **rate_exceeded** | 호출 한도·쿼터 초과(429, Docker Hub pull limit) | 추가 |
| other | 위에 없음·원인 불명·검사 도구의 의도적 실패 | 추가(규약은 팀 확정 전) |

## 겹칠 때의 규칙
`arg/labels.py` 의 `BOUNDARIES` 참조. 요점: 패키지·모듈은 dependency_conflict, 이미지는 image_pull_error, 폐기된 버전은 unsupported,
자격 증명은 missing_secret_or_config 가 not_found 보다 우선. 429 는 rate_exceeded, 연결 실패는 network_error.
**경고(warning, DeprecationWarning, 러너의 "Node 20 is being deprecated")는 오류가 아니다.** 실패를 일으킨 줄로 판단한다.

## 이름 변경: network_timeout → network_error
시간 초과뿐 아니라 연결 실패·DNS·TLS 오류까지 포함하도록 일반화했다. 데모 케이스(`data/ci/ci_failure_cases.jsonl`)와 합성기(`arg/gen/synth.py`)는 예전 이름을 쓰므로 `data/ci/labels.json` 에 두 이름이 모두 있다(후속에서 이전).

## 한계와 다음 단계
- 추가 5종은 **모델 프롬프트에 정의를 넣어 측정하기 전**이다. 기존 측정(8종+unsupported 일부)과 점수를 직접 비교할 수 없다. 정답이 확정되면 `arg rescore` 로 기존 응답을 다시 채점할 수 있다.
- 데이터셋 지문(`cases_digest`)은 케이스 내용만 해시하므로 `labels.json` 확장은 기존 결과의 비교 가능성을 깨지 않는다.
- 합성 생성기(`arg/gen/synth.py`)는 아직 8종만 만든다. 새 라벨의 합성 케이스·오라클은 후속 작업이다.
- 측정용 프롬프트 초안(v3)은 ARG 저장소 밖 작업 폴더에 있고, ARG 의 프롬프트 템플릿에는 아직 반영하지 않았다.
