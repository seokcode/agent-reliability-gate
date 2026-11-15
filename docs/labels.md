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

## 후보 탐지 규칙 (느슨판)

`arg/datasets/unspecified.py` 의 `classify(log)` 는 모델 없이 후보를 고른다: 래퍼 줄(종료 코드·task 실패)이 있고, 환경 블록·단계 표시·경고를 뺀 나머지 줄에 원인으로 읽히는 줄(오류·실패 단어, 오류 코드, 스택 프레임, 래퍼가 아닌 `##[error]`)이 없을 때 후보다. **키워드 기반이라 원인 키워드가 없는 원인 줄을 놓친다**(예: `37 vulnerabilities found`, `Pattern ... does not match any files`, `go mod tidy` 안내). 그래서 이 판은 '후보'일 뿐이다.

## 결정적 1차 규칙 T1 (엄격판) — 로그에 `exit code 1` 만 있으면 자동으로 정답이 나오게

`##[error]Process completed with exit code 1.` 줄은 GitHub Actions 실패 로그 끝에 **거의 항상** 붙는다(감사 대상 30건 중 23건). 그래서 "그 줄이 있으면 무조건 한 라벨"은 틀린다. 규칙은 이렇다.

> 래퍼 줄(종료 코드·task 실패·npm ELIFECYCLE 등)을 소음으로 보고 걷어 낸 뒤, **실패한 단계가 출력한 내용이 하나도 남지 않으면** `unspecified_failure`.

- 구현: `arg/datasets/unspecified.py` 의 `classify_strict` / `last_step_output`, 규칙 진입점 `arg/t1_rules.py`.
- "실패한 단계의 출력"은 마지막 단계 경계(`##[endgroup]`, `shell:`) 뒤에서 env/with 블록·단계 표시·경고·래퍼를 뺀 줄이다.
- 모델 호출이 없다(비용·지연 0). 이 규칙으로 확정한 호출은 결과 JSON 케이스에 `label_source: "rule"` 이 붙고 `run.evaluator.t1_rules`/`t1_rule_calls` 에 켠 규칙과 건수가 남는다.

### 두 가지 용도를 섞지 마라

| 용도 | 쓰는 법 | 이유 |
|---|---|---|
| (a) 운영 분류 | `arg run --t1-rules unspecified` 처럼 **명시적으로 켰을 때만** 해당 케이스의 모델 호출을 생략 | 정답이 없는 운영에서 비용·지연을 줄이고 '원인 미지정'을 일관되게 처리 |
| (b) 평가용 정답 제안 | `arg datasets suggest --cases ... --ids audit.csv --out suggestions.csv` 가 `suggested_label`·`tier` 를 채움 | 사람 감사가 '확인만' 하게 한다. **제안은 정답이 아니다** |

- **정답이 있는 평가에서는 기본으로 꺼 둔다.** 켜면 correctness 가 모델이 아니라 규칙의 점수를 섞어 모델 비교가 오염된다. base/head 의 T1 설정이 다르면 비교는 '비교 불가'로 표시한다.
- 제안은 두 단계다. `strict`(위 규칙, 라벨을 채움)와 `weak`(래퍼 전용이지만 단계 출력이 있음 → 라벨은 비우고 힌트만).

### 검증 (수집 로그 3,048건, 모델 호출 없음, 2026-11-15)

기준은 5모델 패널의 새 합의(14라벨 프롬프트, 재합의한 220건: 후보 160 + 대조군 60). 합의가 정답이라는 보장은 없다.

| 판 | 규칙이 라벨한 건수(3,048 중) | 재합의 220건에서 정밀도 | 재현율 | 합의와 모순된 사례 |
|---|---:|---:|---:|---|
| 느슨판 `classify` | 160 | 0.24 (39/160) | 0.80 | `other` 58, `not_found` 7, `dependency_conflict` 4, 그 밖 3, 합의 없음 49 |
| 엄격판 `classify_strict` | 17 | 0.65 (11/17) | 0.22 | **없음**(어긋난 6건은 모두 '합의 없음') |

- 느슨판의 어긋남은 대부분 단계 출력(보안 점검의 `N vulnerabilities found`, `no assets to download`, `go mod tidy` 안내, 도움말·표)이 있는데 원인 키워드가 없어서 후보로 올라온 경우다. 이를 키워드로 계속 막는 것은 데이터에 맞춘 땜질이라 하지 않고, **구조(단계 출력 없음)** 로 바꾼 것이 엄격판이다.
- 엄격판은 합의와 모순된 라벨이 하나도 없지만 재현율이 낮다. 합의가 `unspecified_failure` 인데 엄격판이 놓친 38건은 단계가 도움말·진행 표시·`Passed` 줄 같은 **정보성 출력**만 낸 경우다. 이것을 원인이 아니라고 보는 판단은 규칙으로 정할 수 없고 모델·사람의 몫이다.
- 그래서 자동 확정(T1)에는 엄격판만 쓰고 느슨판은 `weak` 힌트로만 쓴다.

### 한계
- 로그가 이미 '핵심 줄 발췌'로 잘려 있으면(수집 로그는 약 11줄 발췌가 많다) 마지막 단계 경계가 없을 수 있다. 그때 엄격판은 발췌 전체를 단계 출력으로 본다.
- 래퍼 앞에 원인이 있더라도 그 줄이 발췌에서 잘려 나갔다면 규칙은 이를 구별하지 못한다(원본 로그 길이에 의존).
- 합의 라벨 자체가 노이즈가 있다. 위 정밀도는 '합의와의 일치'이지 사람 감사 결과가 아니다.
- 임의의 사용자 스크립트가 찍는 오류 문구(`sharp built with emscripten 6.0.9` 같은 사용자 정의 검사)는 어떤 키워드 규칙으로도 원인으로 인식할 수 없다. 이것은 엄격판에서는 '단계 출력이 있음'으로 걸러진다.

## 아직 반영하지 않은 것
- `router.human_priority` 의 `predicted_other` 가중치처럼 "정보가 적은 예측"을 우선 검토하는 신호에 `unspecified_failure` 를 추가하는 일(가중치는 실제 로그 536건으로 맞춘 값이라 새 라벨로 다시 맞춘 뒤에 넣는다).
- 합성 케이스(`data/ci`)의 8종 라벨 집합과 `arg/datasets/build_real.py` 의 라벨 목록.
