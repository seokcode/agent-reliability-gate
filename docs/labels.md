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
| missing_secret_or_config | 시크릿·토큰·환경 변수·설정 값이 없거나 비었거나 만료·무효. **로그인·인증 실패(401, Bad credentials, authentication failed)도 여기** |
| network_error | 연결 실패·시간 초과·DNS·TLS·외부 서비스 장애(5xx). 인증·권한 사유가 없을 때 |
| unsupported | 버전·이미지·플랫폼·형식 자체가 폐기·지원 종료 |
| permission_denied | 자격 증명은 인정되나 권한이 없음(403, Resource not accessible). 자격 증명 자체가 틀리면 missing_secret_or_config |
| not_found | 파일·경로·명령어·산출물·리소스를 찾지 못함(404 포함) |
| rate_exceeded | 호출 한도·쿼터 초과(429). 401·403·단순 연결 불량과 다름 |
| **unspecified_failure** | 종료 코드·task 실패·`Request failed`만 보이고 **상태 코드·원인 줄이 로그에 없음** |
| other | 원인(실패한 단계·이유)은 보이나 위 라벨에 없음. 원인 자체가 안 보이면 unspecified_failure |

## 경계 문구 — 로그인·인증·`Request failed` 를 어느 라벨로 볼 것인가 (새 라벨 없음, 2026-11-15)

사람 감사 30건 중 14건에서 합의와 사람 라벨이 갈렸고(`audit_list_v2_human.csv`), 갈린 건의 대부분이 고위험 라벨(`permission_denied`, `missing_secret_or_config`)과 `other`·`unspecified_failure`·`not_found` 사이의 경계였다. 수집 로그 3,048건을 센 결과(`reports/13`) **로그인·인증 실패는 약 80건(2.6%)이고 그 84%가 이미 `missing_secret_or_config`로 안정 합의**되며, `request failed` 계열 38건(1.2%)은 원인이 아니라 뒤 줄·상태 코드가 원인인 래퍼다. 그래서 **새 라벨(auth_failure 등)은 만들지 않고 정의의 경계 문구만 보강**한다. 라벨 목록·이름·개수(14종)는 그대로다.

| 상황 | 라벨 | 예시 |
|---|---|---|
| 로그인·인증 실패(401, Bad credentials, authentication failed, invalid/expired token, npm E401, docker/ssh 로그인 거절) | missing_secret_or_config | `Bad credentials - https://docs.github.com/rest`, `npm error code E401`, `unauthorized: personal access token is expired` (수집 로그) |
| 인증은 되었으나 권한 부족(403, Resource not accessible, insufficient scope) | permission_denied | `Resource not accessible by integration` (수집 로그, `##[error]Request failed due to following response errors:` 바로 뒤) |
| `Request failed` · `HTTP request failed` · `Request failed with status code N` | **래퍼이므로 뒤 상태 코드·메시지로 판단** | 401→missing_secret_or_config, 403→permission_denied, 404→not_found, 429→rate_exceeded, 5xx·연결 오류→network_error |
| `Request failed`·로그인 단계 실패만 있고 상태 코드·사유 줄이 없음 | unspecified_failure | `##[error]Docker login for 'ghcr.io' failed with exit code 1`, 앞에 사유(401, unauthorized, expired)가 없음(수집 로그 v4-183; 이 건은 사람 감사에서 `other`로 판단했다) |
| 테스트 이름·debug 로그에 '401'·'unauthorized' 문자열만 있음 | 그 줄은 원인이 아니다. 실제 원인으로 라벨 | `onUnauthorized replace...`(테스트 이름), `auth-jwt : http 401`(debug 줄) (수집 로그에서 인증 패턴 98건 중 약 18건이 이런 오탐) |
| 서버 쪽 debug 로그의 인증 거절(실패한 작업의 원인이 아님) | other | `failed to authorize request from '<ip>': missing basic auth` (수집 로그) |
| 연결 불가·DNS·TLS·서비스 장애, 인증·권한 사유 없음 | network_error | 일반 예시: `getaddrinfo ENOTFOUND`, `connection reset by peer`, `503 Service Unavailable` |
| **원인이 안 보이는데 고위험 라벨을 붙이고 싶을 때** | unspecified_failure 또는 other | 원인 줄이 없으면 unspecified_failure, 원인은 보이나 분류에 없으면 other. `permission_denied`·`missing_secret_or_config` 는 **근거 줄이 있을 때만**(모델이 원인 없는 로그에서 고위험 라벨을 지어낸 사례가 감사 30건 중 2건이었다) |

- "수집 로그" 예시는 마스킹된 실제 로그의 핵심 줄이고, "일반 예시"는 흔한 오류 문구다(수집 로그에서 확인한 것이 아니다).
- `other` 와 `unspecified_failure` 의 차이: 앞은 "원인(실패한 단계·이유)은 보이나 분류에 없다", 뒤는 "원인이 안 보인다". 같은 로그인 실패라도 사유 줄이 보이면 `missing_secret_or_config`/`permission_denied`, 사유가 전혀 없으면 `unspecified_failure` 또는 `other`.
- 코드: `arg/datasets/labels.py` 의 `TAXONOMY`(설명 문자열)와 `BOUNDARIES`(이 표). 이 문자열은 **모델 프롬프트에 쓰이지 않는다**(아래 참고).

### 추가 규칙 두 가지 (사용자 결정, 2026-11-15)

| 상황 | 라벨 | 설명 |
|---|---|---|
| **에러가 여러 개** 있어 로그만으로 어느 것이 실패를 일으켰는지 정할 수 없음, 또는 **`exit code 1` 만** 발생 | `unspecified_failure` | 하나의 근본 원인을 지목할 수 없으면 원인 미지정으로 본다 |
| **에러와 warning 이 함께** 있음 | **에러가 우선** | 경고(`##[warning]`, Deprecation 등)는 원인 후보에서 제외하고 에러 줄로 라벨한다. 에러가 하나도 없고 경고뿐이면 `other`(원인이 안 보이면 `unspecified_failure`) |

- "에러가 여러 개"의 해석(구현 시 명시한 가정): **서로 다른 종류의 에러가 둘 이상이고 어느 것이 원인인지 로그로 정할 수 없을 때**다. 첫 오류의 후속 오류(연쇄)나 같은 원인의 반복은 하나로 보고, 그 원인으로 라벨한다(예: `npm error code ERESOLVE` 뒤에 따라오는 `exit code 1` 은 dependency_conflict). 이 가정이 사용자 의도와 다르면 알려 달라.
- 위 "래퍼 앞에 원인 줄이 있으면 그 원인으로 라벨"과 충돌하지 않게 정리: 원인 줄이 **하나로 모이면** 그 원인, **여럿으로 갈라지면** unspecified_failure.
- 이 두 규칙도 `BOUNDARIES` 문서·사람 감사 도구의 정의에만 반영했고 **모델 프롬프트와 결정적 1차 규칙(T1 엄격판)에는 적용하지 않았다**(프롬프트 변경은 기존 벤치마크와 비교 가능성을 깨므로 재측정 후 반영). 사람 감사 30건 중 이 규칙으로 달라질 수 있는 건은 별도로 다시 볼 필요가 있다.

### C안 (사용자 결정, 2026-11-15) — `unspecified_failure` 와 `other` 의 구분 기준

사람 감사 62건에서 사람 정답 `unspecified_failure` 41건 중 40건이 래퍼(`##[error]Process completed with exit code N`) 외에 `##[error]` 줄이 없는 로그였고, 기존 정의("점검·정책 메시지 뒤 종료 코드 = other")와 같은 로그를 두 라벨이 모두 설명하려는 충돌이 있었다(`reports/15`). 그래서 기준을 하나로 정한다.

| 로그 상태 | 라벨 |
|---|---|
| 점검·정책 도구나 평문이 **실패 내용을 설명**한 줄이 있음(허용 목록 위반, 린트·서식 지적, 취약점 N건 등) | `other` (분류에 맞는 원인이 따로 있으면 그 라벨) |
| **종료 코드·래퍼 줄뿐**이고 설명·상태 코드·원인 줄이 없음(앞은 명령 에코·환경 변수·성공 출력·도움말뿐) | `unspecified_failure` |

**판단 순서도** (위에서부터 처음 맞는 칸으로 정한다):
1. 래퍼 줄(`##[error]Process completed with exit code N`, `Task failed`, `Execution failed for task`, `make: *** Error N`, npm `ELIFECYCLE`)과 경고(`##[warning]`, Deprecation)를 지운다. 이 줄들은 원인이 아니다.
2. 남은 줄에서 특정 라벨(401→missing_secret_or_config, 403→permission_denied, 테스트 실패 출력→test_failure, `ERESOLVE`→dependency_conflict …)로 모이는 **원인이 하나**면 그 라벨. 첫 오류의 후속 오류·같은 원인의 반복은 하나로 본다. (에러와 warning 이 같이 있으면 에러 우선)
3. 원인 라벨은 없지만 도구·정책·평문이 **실패 내용을 설명**하고 있으면 `other`. 도구가 지적을 **여러 건** 설명해도 `other`다(하나의 도구가 낸 설명이므로 원인 미상이 아니다).
4. **서로 무관한 에러들이 설명 없이 여럿** 나열되고 어느 것이 실패를 일으켰는지 정할 수 없으면 `unspecified_failure`.
5. 남은 줄이 없거나 설명 없는 정보성 출력(명령 에코, 환경 변수 블록, `Passed`, 도움말)뿐이면 `unspecified_failure`. 이때 고위험 라벨(`permission_denied`, `missing_secret_or_config`)을 추측해 붙이지 않는다.

- 위의 "추가 규칙 두 가지"와의 관계: "에러가 여러 개 → unspecified_failure"는 3번(설명 있음 → other)보다 **뒤**다. 도구가 설명한 여러 지적은 other, 설명 없이 갈라진 에러들은 unspecified_failure. "exit code 1 만 → unspecified_failure"는 5번과 같다.
- 로그 예시(수집 로그, 마스킹): 
  - `other`: `(not a model we ship)` / `A starter may only pin a model listed under "ship"...` / `##[error]Process completed with exit code 1.` (v4-1063, 점검 도구가 허용 목록 위반을 설명)
  - `unspecified_failure`: `Run <명령>` 뒤에 설명 줄 없이 `##[error]Process completed with exit code 1.` (사람 감사 사례, `regression_test/c_definition_conflicts.csv` 와 `reports/15` 참고)
- 이 기준은 **문서·사람 라벨링 도구 정의에만 반영**했다. 모델 프롬프트와 T1 엄격판은 바꾸지 않았다(프롬프트를 바꾸면 기존 벤치마크와 비교 불가, 재측정 필요). 이미 한 사람 감사 라벨 중 이 기준과 충돌할 수 있는 건은 `regression_test/c_definition_conflicts.csv` 에 모았고 **사용자가 재확인해야 한다**(자동으로 바꾸지 않았다).

### 이 문구가 모델 프롬프트에 영향을 주는가 — 주지 않는다 (확인 근거)
- `arg/datasets/labels.py` 의 `TAXONOMY`·`BOUNDARIES` 는 `tests/` 외에는 어디서도 import 되지 않는다(`grep -rn "TAXONOMY" arg` 결과는 정의 한 줄뿐).
- 분류 에이전트 프롬프트는 `data/ci/prompts/*.txt`(ci_terse, ci_full, ci_full2a/2b, ci_full3, ci_fix)이며 이번에 바꾸지 않았다. 검증 벤치(P1X3 등)의 13라벨 프롬프트는 이 저장소 밖(`cloud_bro_4/data/external/gha/bench/`)에 있고 건드리지 않았다.
- 따라서 이번 변경은 문서·사람 라벨링 도구의 정의에만 반영되고, 기존 벤치마크 결과와의 비교 가능성은 유지된다.

### 프롬프트 반영 제안 (미적용 — 적용하면 모델 출력이 달라지므로 재측정이 필요하다)
모델이 로그인·`Request failed`를 더 일관되게 분류하게 하려면 분류 프롬프트의 라벨 설명에 아래 문구를 넣는 안을 검토할 수 있다. **이번 PR에서는 적용하지 않았다.** 적용하려면 P1X3 대비 v2 정답 세트(사람 반영판)로 base 정확도·`unspecified_failure`·고위험 라벨 정확도·반복 일치를 다시 재고, 같은 프롬프트로 base/head 를 다시 만들어야 한다(프롬프트 지문이 바뀌면 이전 결과와 비교 불가).
1. `missing_secret_or_config`: "로그인·인증 실패(401, Bad credentials, authentication failed, invalid·expired token, npm E401)도 포함."
2. `permission_denied`: "인증은 되나 권한 부족(403, Resource not accessible). 자격 증명이 없거나 틀리면 missing_secret_or_config."
3. 공통: "`Request failed`·`HTTP request failed` 는 원인이 아니라 래퍼다. 뒤의 상태 코드·메시지로 판단하고, 보이지 않으면 unspecified_failure."
4. 공통: "원인이 로그에 보이지 않으면 permission_denied·missing_secret_or_config 를 추측해서 붙이지 말고 unspecified_failure 또는 other."
5. 공통: "테스트 이름·debug 로그에 401·unauthorized 가 문자열로만 나오면 실패 원인으로 보지 않는다."
6. (C안, 2026-11-15 갱신) `unspecified_failure`: "`##[error]Process completed with exit code N` 같은 종료 코드·래퍼 줄만 있고 그 앞에 실패를 설명하는 줄(도구 지적, 상태 코드, 오류 메시지)이 없으면 이 라벨." `other`: "점검·정책 도구나 평문이 실패 내용을 설명했지만 위 라벨에 맞지 않으면 이 라벨(허용 목록 위반, 린트·서식 지적, 취약점 N건 등). 종료 코드 줄이 뒤에 붙어 있어도 설명이 있으면 other."

## 검사 도구의 의도적 실패는 `other` 다 (#202, 2026-11-16)

### 결정
- **새 라벨을 만들지 않는다.** 린트·서식·취약점 검사·생성 파일 드리프트·라이선스 정책처럼 **도구가 지적 내용을 보고하려고 일부러 실패한 경우**는 `other` 다. `other` 의 정의(위 C안)가 이미 이 경우를 포함하고, 라벨을 추가하면 데이터셋 지문이 바뀌어 이전 결과와 비교할 수 없다.
- 검사 도구 자체가 돌지 못한 경우는 그 원인 라벨이다. 예: 린터를 빌드한 Go 가 프로젝트보다 낮음 → `dependency_conflict`, 취약점 DB 에 연결하지 못함 → `network_error`.
- 이 규약은 분류 프롬프트 `classify-p1`(`arg/prompts/templates/classify_p1.txt`)의 세 곳에 들어 있다: `other` 정의의 괄호, boundaries 의 "A tool that fails ON PURPOSE …" 줄, 서식 검사 예시(`2 files would be reformatted`). `tests/test_check_tool_boundary.py` 가 세 곳이 빠지지 않았는지 확인한다.

### `other` 가 나오면 게이트는 어떻게 하나
- `other` 는 고위험 라벨(`router.HIGH_RISK`: `permission_denied`, `missing_secret_or_config`)이 아니라서 **그 자체로는 사람 검토로 보내지 않는다.** 2026-11-13 확장 측정(공개 CI 로그 150건, 이슈 #202 본문)에서 `other` 가 합의 라벨의 약 20%였다. 모두 보내면 검토 큐가 넘친다.
- 사람 검토 우선순위(`arg/review.py`, 가중치 `arg/human_priority_weights.json`)에서 `predicted_other` 는 **-0.28** 이다. 실제 로그 536건에서 `other` 예측은 오답이 적었다. 반복 불일치(+0.62)와 겹치면 0.34 로 여전히 위쪽에 오고, 혼자면 순위가 내려간다. 그래서 "`other` 이면서 반복마다 라벨이 갈린 케이스"만 사실상 사람에게 간다. 가중치는 바꾸지 않았다.
- 정답 비교(correctness)에서는 다른 라벨과 똑같이 채점한다.

### 규약을 프롬프트에 넣기 전후 (실호출, 2026-11-16)
`data/boundary/check_tool_failures.jsonl` 16건(검사 도구 실패 10 + 비슷해 보이는 진짜 실패 대조군 6), 반복 3회, 판정 없음. "전"은 위 세 곳만 뺀 덮어쓰기(`data/boundary/prompts/before_202.txt`, 프롬프트 지문 `0fbf40e0adb8d354`, 기본 템플릿과의 차이가 이 세 곳뿐인 것은 테스트가 확인한다), "후"는 현재 기본 템플릿(`931174f922c65894`)이다.

| 모델 | 검사 실패 → `other` (전 → 후) | 대조군 정답 (전 → 후) | 검사 실패를 무엇으로 잘못 봤나(전) | (후) |
|---|---|---|---|---|
| solar-pro4 | 3/30 → **27/30** | 18/18 → 17/18 | dependency_conflict 15, compile_error 6, build_error 4, test_failure 2 | dependency_conflict 3(`go mod tidy` 검사) |
| solar-mini4 | 0/30 → **26/30** | 18/18 → 18/18 | unspecified_failure 16, compile_error 6, dependency_conflict 6, test_failure 2 | dependency_conflict 3(`go mod tidy`), compile_error 1(eslint) |

- **모델 간 편향이 줄었다.** 규약이 없을 때 pro4 는 `dependency_conflict` 로, mini4 는 `unspecified_failure` 로 쏠려 같은 입력에서 서로 다른 오답을 냈다. 규약을 넣은 뒤 두 모델은 같은 케이스(`go mod tidy` 검사) 하나만 똑같이 틀린다. 정확도 차이가 모델 능력이 아니라 규약 해석 차이였다는 이슈의 의심을 뒷받침한다.
- 대조군은 거의 그대로다(pro4 1건이 `dependency_conflict` → `unsupported` 로 바뀜). 규약이 진짜 컴파일·테스트·의존성 실패까지 `other` 로 끌어당기지는 않았다.
- `go mod tidy` 드리프트 검사는 두 모델 모두 `dependency_conflict` 로 본다. go.sum 차이가 의존성 파일이라 경계가 애매하다. 지금 규약으로는 `other`(검사 도구가 의도적으로 실패)이고, 바꾸려면 사람이 정해야 한다.

### 한계
- 세트는 공개 도구 출력 형식을 본떠 **직접 만든 16건**이다(`status: provisional`). 이슈가 말한 정답 후보 33건(공개 CI 로그, 팀 폴더)은 이 저장소에 없어 쓰지 못했다.
- 반복 3회, 모델 2개. 케이스가 적어 비율의 불확실성이 크다.
- 호출별 라벨과 요약은 `data/boundary/results_2026-11-16.json` 에 있다(합성 로그라 원문 문제 없음, 응답 본문은 넣지 않았다).

## unspecified_failure 와 other, 다른 라벨의 구분

- `##[error]Process completed with exit code 1.`, npm 도움말만 찍고 종료, Gradle `Execution failed for task`, `make: *** Error 1`, `Task failed` 처럼 **실패했다는 사실만** 있고 앞에 설명이 없으면 `unspecified_failure`.
- 같은 래퍼 앞에 원인 줄이 있으면 **그 원인 라벨**이다(`npm error code ERESOLVE` → dependency_conflict, 테스트 실패 출력 → test_failure, 403 → permission_denied). Gradle task 실패 뒤에 테스트 실패 출력이 있으면 test_failure.
- 원인은 보이는데 분류에 없으면 `other`(서식·린트처럼 의도적으로 실패하는 검사, 취소, CI 플랫폼 자체 실패). **C안(2026-11-15)**: 도구·정책이 실패 내용을 설명한 줄이 있으면 뒤에 종료 코드가 붙어 있어도 `other`, 설명 없이 종료 코드뿐이면 `unspecified_failure`(위 "C안" 절의 판단 순서도).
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
