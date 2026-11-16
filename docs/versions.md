# 모델·프롬프트 버전 기록

평가 결과(`arg run`의 결과 JSON, API의 실행 조회, 비교 리포트, 웹 콘솔)에 **어떤 모델과 어떤 프롬프트로 돌렸는지**를 기록한다.
판정 모델이 업데이트되면 에이전트를 바꾸지 않아도 점수가 달라질 수 있고(1차 검증 서면 피드백 4절), 같은 이름의 프롬프트 파일이 PR에서 고쳐지면 두 실행이 다른 프롬프트를 쓴 것이 된다.
이 문서는 무엇을 기록하고, 어떻게 비교에 쓰이며, 무엇을 알 수 없는지 적는다. 구현: `arg/versions.py`.

## 1. 모델

에이전트 모델, 판정 모델, 교차 판정 모델 각각에 대해 **요청한 이름**과 **응답에서 받은 값**을 둘 다 기록한다. 응답에 없는 값은 비워 두고 "모름"으로 표시한다(추정해서 채우지 않는다).

| 기록 | 에이전트(`run.agent`) | 판정(`run.evaluator`) | 교차 판정(`run.evaluator`) | 출처 |
|---|---|---|---|---|
| 요청한 이름 | `model` | `judge_model` | `judge_cross_model` | 실행 설정 |
| 응답 식별자 목록 | `response_models` | `judge_response_models` | `judge_cross_response_models` | 응답 본문의 `model` |
| 식별자별 호출 수 | `response_model_counts` | `judge_response_model_counts` | `judge_cross_response_model_counts` | 〃 |
| 식별자가 없던 호출 수 | `response_model_missing_calls` | `judge_response_model_missing_calls` | `judge_cross_response_model_missing_calls` | 〃 |
| 게이트웨이 상위 모델 이름 | `gateway_model_names` | `judge_gateway_model_names` | `judge_cross_gateway_model_names` | 응답 헤더 `x-litellm-model-name` |
| 게이트웨이 배포 식별자 | `gateway_model_ids` | `judge_gateway_model_ids` | `judge_cross_gateway_model_ids` | 응답 헤더 `x-litellm-model-id` |
| 게이트웨이 버전 | `gateway_versions` | `judge_gateway_versions` | `judge_cross_gateway_versions` | 응답 헤더 `x-litellm-version` |
| 상태 | `version_status` | `judge_version_status` | `judge_cross_version_status` | 위 값에서 계산 |

`version_status` 값:
- `snapshot`: 응답 식별자 중 요청한 이름과 다른 것이 있다(제공사가 별칭 뒤의 식별자를 알려 준다).
- `alias_only`: 응답 식별자가 모두 요청한 이름과 같다(제공사가 실제 버전을 알려 주지 않는다).
- `unknown`: 이 실행에서 응답 식별자를 하나도 받지 못했다.
- (결과 JSON에는 없음) 예전 결과는 필드가 없으므로 화면·API·리포트가 `no_record`(기록 없음)로 표시한다.

한 실행 안에서 서로 다른 식별자가 둘 이상 관측되면(`response_models`나 `gateway_model_names`의 길이가 2 이상) 실행 도중 모델이 바뀐 것일 수 있다.
`arg run`은 이를 실행 로그에 경고로 남기고, 비교 리포트의 권고에도 `base`/`head` 중 어느 쪽인지 적는다.

### 실제로 확인한 응답 (2026-11-16)

LiteLLM 1.104.0을 거쳐 Upstage `solar-mini4`를 호출했다(직접 호출 2회, `arg run` 1회, 총 3회):
- 응답 본문의 `model`은 `solar-mini4`로, **요청한 별칭과 같았다**. `system_fingerprint`는 `null`이었다.
- 헤더 `x-litellm-model-name`은 `openai/solar-mini4`, `x-litellm-model-id`는 64자 해시, `x-litellm-version`은 `1.104.0`이었다. `x-litellm-model-api-base`도 오지만 내부 주소일 수 있어 기록하지 않는다.
- 결과 JSON의 `version_status`는 `alias_only`로 기록됐다.

**한계:** 이 제공사는 별칭 뒤의 날짜·스냅샷 식별자를 알려 주지 않으므로, 제공사가 같은 별칭의 모델을 몰래 바꾸는 것은 이 기록으로 감지할 수 없다. 감지되는 것은 응답 식별자가 달라지는 경우와, 게이트웨이 설정의 상위 모델 이름(`openai/solar-mini4` 등)이나 게이트웨이 버전이 달라지는 경우다. 다른 제공사의 응답 필드는 확인하지 않았다.

### 비교에서 쓰이는 방식 (`arg compare`, `arg report`, `arg gate`)

| 경우 | 처리 |
|---|---|
| 판정 모델의 응답 식별자가 양쪽에 있고 겹치지 않음 | **비교 불가**(기존 규칙, #191) |
| 판정 모델의 게이트웨이 상위 모델 이름이 양쪽에 있고 겹치지 않음 | **비교 불가**(이 기능에서 추가) |
| 판정 모델의 게이트웨이 배포 식별자만 다름(상위 모델 이름은 같음) | 권고(설정 변경 여부 확인). 키 교체로도 바뀔 수 있어 차단하지 않음 |
| 에이전트 모델: 요청한 이름이 같은데 응답·게이트웨이 식별자가 다름 | 권고(에이전트 모델이 바뀐 비교다). 변경 내용이므로 비교를 막지 않음 |
| 교차 판정 모델의 식별자가 다름 | 권고. 교차 판정은 점수가 아니라 사람 검토 분기에만 쓰이므로 비교를 막지 않음 |
| 한쪽에만 기록이 있음 | 권고("기록이 base/head 쪽에는 없다"). 비교를 막지 않음 |
| 양쪽 모두 기록이 없음(예전 결과) | 권고 없음. 리포트 표에 "기록 없음" |
| 한 실행 안에서 식별자 둘 이상 | 권고(어느 쪽인지 표시) |
| 게이트웨이 버전이 다름 | 권고 |

`arg report`(PR 코멘트·요약)에는 "모델·프롬프트 버전 기록" 표가 들어간다. 비교 JSON의 `comparison.versions`와 `base.versions`/`head.versions`에도 같은 요약이 있어 웹 콘솔이 읽는다.

## 2. 프롬프트

| 필드(`run.agent`) | 뜻 |
|---|---|
| `prompt_id` | 실행에 지정한 프롬프트. 저장소 버전이면 `name@vN`, 파일이면 파일 이름 |
| `prompt_name` | `prompt_id`에서 `@vN`을 뗀 이름 |
| `prompt_version` | 버전(정수). `name@vN`으로 지정했거나 저장소에서 가져왔을 때만 있고, 없으면 `null`(버전 정보 없음) |
| `prompt_source` | `registry`(프롬프트 저장소) / `file`(프롬프트 파일) / `builtin`(내장 템플릿) |
| `prompt_digest` | 프롬프트 본문의 sha256 앞 16자(CRLF/LF 정규화). 버전이 없어도 내용으로 같은 프롬프트인지 대조할 수 있다 |

판정 프롬프트는 기존대로 `judge_prompt_digest`(구획별 지문 포함)로 기록하고, 리포트 표에 지문과 권장본 여부를 함께 보여 준다.

### 프롬프트 저장소 버전과 실행의 연결

프롬프트 저장소(`POST /v1/projects/{slug}/prompts`)는 올릴 때마다 같은 이름의 `max+1` 버전을 불변 본문으로 저장한다(#57). 이전에는 평가 실행이 그 버전을 가리키지 않았다. 이제:

- **API로 실행을 제출할 때** `prompt_id`를 다음처럼 지정한다.
  - `name@vN`: 그 버전. 저장소에 없으면 422.
  - `name:라벨`(`latest` 포함): 라벨이 가리키는 버전. 없으면 422.
  - 이름만: 저장소에 있으면 **최신 버전으로 해석**하고 응답의 `warnings`에 알린다(고정하려면 `name@vN`). 저장소에 없으면 파일 이름으로 실행하고 "버전 정보 없음"을 `warnings`에 알린다.
- 해석된 실행은 `prompt_version_id`(저장소 행)를 채우고 `prompt_id`를 `name@vN`으로 기록하며, 실행 Job에 `ARG_PROMPT_SOURCE=registry`를 넘긴다. Job은 본문을 `GET /v1/projects/{slug}/prompts/{name}/versions/{N}`에서 받아(토큰은 이 주소에만, 리디렉션·프록시 없음) 내용 지문이 API가 알려 준 값과 같은지 확인한 뒤 실행한다. 재시도는 원래 실행과 같은 버전을 쓴다.
- 실행 조회(`GET /v1/projects/{slug}/runs/{id}`)의 `prompt`에 `name`, `version`, `prompt_version_id`, `linked`가 있고, 결과가 올라온 뒤에는 `versions`(에이전트·판정·교차 판정 모델과 프롬프트 요약)가 있다.

### CLI

- `arg run --prompt NAME`: 파일 `NAME.txt`로 실행한다. 버전이 없으므로 결과에 `prompt_version: null`이고, 실행 시작에 "버전 정보 없음" 안내를 한 번 출력한다.
- `arg run --prompt NAME@vN`: 파일 `NAME@vN.txt`를 읽고 버전 N을 기록한다(`prompt_source: file`).
- `--prompt-ref name@vN --prompt-source registry`: 저장소에서 받은 본문을 임시 파일로 실행하는 Job이 쓰는 옵션이다.

### 비교에서 쓰이는 방식

- 이름과 버전이 같은데 내용 지문이 다름 → 권고(버전이 불변 본문을 가리키지 않는다. 어느 쪽 기록이 맞는지 확인).
- 한쪽에만 버전이 없음(새 결과 기준) → 권고(버전으로 대조할 수 없고 지문만 비교된다).
- 이름이 같고 지문이 다름 / 이름이 다르고 지문이 같음 → 기존 권고(#159).

## 3. 확인하지 못한 것

- 다른 제공사(OpenAI, Anthropic 등)가 응답에 어떤 모델 식별자를 돌려주는지는 확인하지 않았다. 코드는 응답 본문의 `model` 값을 그대로 기록한다.
- PostgreSQL 환경에서 새 API 시험(`tests/api/test_run_versions.py`)은 이 PC에서 실행하지 못했다(sqlite만 통과, PostgreSQL 변형은 건너뜀). DB 컬럼은 추가하지 않았다(`prompt_version_id`는 기존 컬럼).
- 쿠버네티스 Job 경로(`KubernetesExecutor`)에서 저장소 프롬프트를 받는 실제 실행은 확인하지 못했다. `ARG_PROMPT_SOURCE` 환경변수 전달과 Job의 가져오기 코드는 단위 시험으로만 확인했다.
- 웹 콘솔의 새 표시는 화면 단위 시험(vitest)으로 확인했고, 실제 브라우저에서 눈으로 본 확인은 아직 하지 않았다.
