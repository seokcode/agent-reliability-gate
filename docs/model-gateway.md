# 모델 호출과 게이트웨이: 기본 solar, 특정 벤더에 묶이지 않는 방법

ARG 는 모델을 **alias 문자열**로 부르고, 모델 호출은 **OpenAI 호환 chat completions 를 말하는 게이트웨이**(현재 구현은 LiteLLM 프록시)를 거칩니다. provider 전용 코드는 없습니다. 이 문서는 현행 동작, 다른 provider 를 붙이는 방법, 자격증명 흐름, 알려진 한계를 정리합니다(이슈 #23).

> 검증 범위: 호출 계약(alias 그대로 전달, LiteLLM 전용 헤더가 없는 서버에서도 동작, 비용은 0 이 아니라 '모름', 일시 오류 재시도)은 **가짜 로컬 HTTP 서버로 자동 시험**했습니다(`tests/test_gateway_neutrality.py`). **실제 다른 provider 의 모델을 호출해 본 적은 없습니다**(키·비용 필요). judge(채점) 모델 교체 시 채점 호환 smoke 도 하지 않았습니다(아래 5절).

## 1. 현행 동작 (레퍼런스: solar)
| 항목 | 기본값 | 바꾸는 법 |
|---|---|---|
| 에이전트 모델 alias | CLI 인자 필수(예: `solar-mini4`) | `arg run --model <alias>` / 평가 실행 요청의 `model` |
| judge 모델 alias | `solar-pro4` | `arg run --judge <alias>` (`none` 이면 judge 없이 규칙 지표만) / 실행 요청의 `judge`(비우면 `none`) |
| 게이트웨이 주소 | `LITELLM_BASE_URL`(코드 기본 `http://127.0.0.1:4000`, 로컬 시험용) | 환경변수 / 차트 `api.upstream.litellmBaseUrl` |
| 게이트웨이 키 | `LITELLM_API_KEY` | `.env`(로컬) 또는 Secret(클러스터, 3절) |

호출 형태: `POST {게이트웨이}/v1/chat/completions` 에 `{"model": <alias>, "messages": [...], "temperature", "max_tokens"}`. alias 는 **그대로** 전달됩니다(시험으로 확인). 429·500·502·503 은 대기 후 최대 20회 재시도합니다.

## 2. LiteLLM 에 의존하는 부분 (다른 게이트웨이에서의 동작)
| 부분 | 쓰는 곳 | 게이트웨이가 제공하지 않으면 |
|---|---|---|
| 응답 헤더 `x-litellm-response-cost` | 호출 비용 | 비용이 `null`(`cost_status=unknown_price`). **0 이 아님** |
| `GET /model/info`(모델별 토큰 가격 등록) | `price_registered` | 미등록으로 취급 → 비용 `null` |
| 응답 헤더 `x-litellm-call-id` | trace 연결 보조 | `null`(호출은 정상) |
| 요청 본문 `metadata`(trace 이름·태그) | Langfuse 콜백으로 전달되는 값 | 무시되는 필드(관측 연결만 약해짐) |
| `GET /health/liveliness` | `/readyz` 의 게이트웨이 상태 | `healthy=false`(핵심 흐름은 막지 않음, DB 만 readiness 기준) |

즉 **호출 자체는 OpenAI 호환이면 어디서든 되고**, 비용·trace 같은 부가 정보만 게이트웨이에 따라 비게 됩니다(비면 `null`/미등록으로 정직하게 표시). 게이트웨이를 LiteLLM 이 아닌 것으로 바꾸려면 비용 측정 경로(헤더 대신 사용량×단가 계산 등)를 새로 정해야 합니다 — 지금은 구현하지 않았습니다.

## 3. 자격증명은 어디에 두는가
| 구분 | provider 의 API 키(예: 모델 회사 키) | ARG 가 쥐는 키 |
|---|---|---|
| 위치 | **게이트웨이 설정/환경**(ARG 는 보지 않음) | 게이트웨이 접근 키 **하나**(`LITELLM_API_KEY`) |
| 로컬 | 게이트웨이 `.env`/설정 | 저장소 `.env`(git 제외) |
| 클러스터 평가 Job | 게이트웨이 쪽 | eval 네임스페이스 Secret `arg-eval-model-key`(키 `key`) → Job 의 `LITELLM_API_KEY`. 없으면 Job 은 뜨지만 모델 호출에서 401 로 실패(`optional: true`, 이슈 #10 에 기록된 한계) |
| 게이트웨이 주소 | — | API 의 `LITELLM_BASE_URL` 을 평가 Job 환경에 **함께 전달**(이 PR 에서 수정, 아래) |

> **이 이슈에서 발견해 고친 결함**: 클러스터 평가 Job 에 `LITELLM_API_KEY` 는 들어갔지만 `LITELLM_BASE_URL` 은 전달되지 않아, Job 이 코드 기본값 `127.0.0.1:4000` 으로 호출하게 되어 클러스터에서는 연결될 수 없었습니다(`arg/executors.py`, 시험 추가). 이제 API 환경의 `LITELLM_BASE_URL` 이 있으면 Job 의 일반 환경변수로 전달됩니다(키가 아니므로 값이 매니페스트에 보입니다).

## 4. 다른 provider 를 붙이는 절차
ARG 쪽 변경은 없습니다. 게이트웨이에서:
1. **alias 등록** — 게이트웨이 설정에 모델 항목 추가(LiteLLM 예, 형식만 보여 줍니다. `<...>` 는 실제 값으로 바꾸세요):
   ```yaml
   model_list:
     - model_name: <alias>                       # ARG 에서 --model 로 쓰는 이름
       litellm_params:
         model: <provider>/<provider-model-id>    # 예: anthropic/..., openai/..., 또는 OpenAI 호환 서버는 openai/<id> + api_base
         api_key: os.environ/<PROVIDER_KEY_ENV>   # 키는 게이트웨이의 환경변수에서 읽는다(ARG 로 오지 않음)
       model_info:
         input_cost_per_token: <단가>             # 3번 항목, 가격 등록
         output_cost_per_token: <단가>
   ```
2. **가격 등록** — 위 `model_info` 의 두 단가. 등록하지 않으면 그 alias 의 비용은 `null`(0 아님)이 되고 비교 화면에는 "가격 미등록"으로 나옵니다. 단가가 **0 으로 등록된 것도 미등록으로 취급**합니다(시험으로 확인). 무료 모델의 비용이 정말 0 이어도 0 으로 표시되지 않으니 주의하세요.
3. **확인** — `arg run --model <alias> --repeats 1 --limit 2 ...` 로 호출이 되는지, 결과 JSON 의 `cost_status` 가 `measured` 인지(`unknown_price` 면 가격 미등록).

## 5. 알려진 한계·위험 (미확인 포함)
- **judge 교체**: judge alias 도 chat completions 로 호출되지만, 채점 라이브러리(GEval)가 judge 의 응답 형식·품질에 의존하므로 모델을 바꾸면 Evidence 점수 분포가 달라질 수 있습니다. 교체 후 호환 smoke 는 **하지 않았습니다**(이슈 #27 남은 항목). 비교는 judge 모델이 같은 실행끼리만 '비교 가능'으로 표시됩니다.
- **클러스터 네트워크 정책**: 차트의 평가 Job 네임스페이스 정책은 API·DNS·**공인 IP 로 나가는 443** 만 허용합니다. 클러스터 안(사설 IP)에 있는 게이트웨이로는 나갈 수 없으므로, 게이트웨이를 클러스터 안에 두면 정책에 그 경로를 추가해야 합니다 — 차트가 아직 그 값을 제공하지 않습니다(**미지원**, 필요하면 이슈로).
- **Job 의 모델 키 Secret 이름 고정**(`arg-eval-model-key`)과 `optional: true` 는 #10 의 알려진 한계 그대로입니다.
- 네이티브 provider SDK 경로는 두지 않습니다(게이트웨이로 충분하다는 이슈 방침).
- 가격표 자체의 정확성(provider 가 단가를 바꿨을 때)은 게이트웨이 설정 소유자의 책임입니다.
