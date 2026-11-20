# 모델 호출과 게이트웨이: 기본 solar, 특정 벤더에 묶이지 않는 방법

ARG 는 모델을 **alias 문자열**로 부르고, 모델 호출은 **OpenAI 호환 chat completions 를 말하는 게이트웨이**(현재 구현은 LiteLLM 프록시)를 거칩니다. provider 전용 코드는 없습니다. 이 문서는 현행 동작, 다른 provider 를 붙이는 방법, 자격증명 흐름, 알려진 한계를 정리합니다(이슈 #23).

> 검증 범위: 호출 계약(alias 그대로 전달, LiteLLM 전용 헤더가 없는 서버에서도 동작, 비용은 0 이 아니라 '모름', 일시 오류 재시도)은 **가짜 로컬 HTTP 서버로 자동 시험**했습니다(`tests/test_gateway_neutrality.py`). 또 **실제 호출 smoke 1회**(아래 6절)로 Upstage 의 OpenAI 호환 엔드포인트에 LiteLLM 없이 직접 호출하고 judge 를 바꿔 보았습니다. 이 키로는 **GPT·Claude 등 다른 회사 모델을 쓸 수 없어**(모델 목록에 Solar 계열만 있음) 다른 회사 모델 호출은 **확인하지 못했습니다**.

## 1. 현행 동작 (레퍼런스: solar)
| 항목 | 기본값 | 바꾸는 법 |
|---|---|---|
| 에이전트 모델 alias | CLI 인자 필수(예: `solar-mini4`) | `arg run --model <alias>` / 평가 실행 요청의 `model` |
| judge 모델 alias | `solar-pro4` | `arg run --judge <alias>` (`none` 이면 judge 없이 규칙 지표만) / 실행 요청의 `judge`(비우면 `none`) |
| 게이트웨이 주소 | `ARG_GATEWAY_URL`(예전 이름 `ARG_GATEWAY_URL` 도 읽음, 코드 기본 `http://127.0.0.1:4000`, 로컬 시험용) | 환경변수 / 차트 `api.upstream.litellmBaseUrl` |
| 게이트웨이 키 | `ARG_GATEWAY_KEY`(예전 이름 `LITELLM_API_KEY`) | `.env`(로컬) 또는 Secret(클러스터, 3절) |

호출 형태: `POST {게이트웨이}/v1/chat/completions` 에 `{"model": <alias>, "messages": [...], "temperature", "max_tokens"}`. alias 는 **그대로** 전달됩니다(시험으로 확인). 429·500·502·503 은 대기 후 최대 20회 재시도합니다.

## 2. LiteLLM 에 의존하는 부분 (다른 게이트웨이에서의 동작)
| 부분 | 쓰는 곳 | 게이트웨이가 제공하지 않으면 |
|---|---|---|
| 응답 헤더 `x-litellm-response-cost` | 호출 비용 | `arg/prices.yaml`(또는 `ARG_PRICES_FILE`)에 단가가 있으면 토큰 × 단가로 **추정**(`cost_status=estimated`, `cost_source=configured_price`, 비교 보고서에 '추정' 안내). 단가도 없으면 `null`(`unknown_price`). **0 이 아님** (#45) |
| `GET /model/info`(모델별 토큰 가격 등록) | `price_registered` | 미등록으로 취급. 단가표에 있으면 추정 비용, 없으면 `null`. API 의 실행 제출 경고('미측정')는 둘 다 없을 때만 나온다(`price_known`) |
| 응답 헤더 `x-litellm-call-id` | trace 연결 보조 | `null`(호출은 정상) |
| 요청 본문 `metadata`(trace 이름·태그) | Langfuse 콜백으로 전달되는 값 | 무시되는 필드(관측 연결만 약해짐) |
| `GET /health/liveliness` | `/readyz` 의 게이트웨이 상태 | 404 면 `GET /v1/models` 가 5xx 가 아닌 응답(키 없이 401 포함)을 주는지로 도달 가능 여부를 본다(#45, Upstage 직접 주소에서 확인). 연결 실패·5xx 는 `healthy=false`(핵심 흐름은 막지 않음, DB 만 readiness 기준) |

즉 **호출 자체는 OpenAI 호환이면 어디서든 되고**, 비용·trace 같은 부가 정보만 게이트웨이에 따라 비게 됩니다(비면 `null`/미등록으로 정직하게 표시). 게이트웨이를 LiteLLM 이 아닌 것으로 바꾸려면 비용 측정 경로(헤더 대신 사용량×단가 계산 등)를 새로 정해야 합니다 — 지금은 구현하지 않았습니다.

## 3. 자격증명은 어디에 두는가
| 구분 | provider 의 API 키(예: 모델 회사 키) | ARG 가 쥐는 키 |
|---|---|---|
| 위치 | **게이트웨이 설정/환경**(ARG 는 보지 않음) | 게이트웨이 접근 키 **하나**(`ARG_GATEWAY_KEY`(예전 이름 `LITELLM_API_KEY`)) |
| 로컬 | 게이트웨이 `.env`/설정 | 저장소 `.env`(git 제외) |
| 클러스터 평가 Job | 게이트웨이 쪽 | eval 네임스페이스 Secret `arg-eval-model-key`(키 `key`) → Job 의 `ARG_GATEWAY_KEY`(예전 이름 `LITELLM_API_KEY`). 없으면 Job 은 뜨지만 모델 호출에서 401 로 실패(`optional: true`, 이슈 #10 에 기록된 한계) |
| 게이트웨이 주소 | — | API 의 `ARG_GATEWAY_URL` 을 평가 Job 환경에 **함께 전달**(이 PR 에서 수정, 아래) |

> **이 이슈에서 발견해 고친 결함**: 클러스터 평가 Job 에 `ARG_GATEWAY_KEY`(예전 이름 `LITELLM_API_KEY`) 는 들어갔지만 `ARG_GATEWAY_URL` 은 전달되지 않아, Job 이 코드 기본값 `127.0.0.1:4000` 으로 호출하게 되어 클러스터에서는 연결될 수 없었습니다(`arg/executors.py`, 시험 추가). 이제 API 환경의 `ARG_GATEWAY_URL` 이 있으면 Job 의 일반 환경변수로 전달됩니다(키가 아니므로 값이 매니페스트에 보입니다).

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
- **judge 교체**: judge alias 도 chat completions 로 호출되지만, 채점 라이브러리(GEval)가 judge 의 응답 형식·품질에 의존하므로 모델을 바꾸면 Evidence 점수 분포가 달라질 수 있습니다. 호환 smoke 는 Solar 계열 안에서 1회 했습니다(6절). 비교는 judge 모델이 같은 실행끼리만 '비교 가능'으로 표시됩니다.
- **클러스터 네트워크 정책**: 평가 Job 네임스페이스 정책은 기본으로 API·DNS·**공인 IP 로 나가는 443** 만 허용합니다. 클러스터 안(사설 IP)에 있는 게이트웨이를 쓰려면 `--set networkPolicy.gateway.namespace=<게이트웨이 네임스페이스> --set networkPolicy.gateway.podLabels.<라벨>=<값> --set networkPolicy.gateway.port=4000` 를 주세요(평가 Job 과 API 에만 그 네임스페이스·포트가 열립니다, 이슈 #72; k3d 에서 허용·차단을 실측). 비워 두면 규칙이 생기지 않습니다.
- **Job 의 모델 키 Secret 이름 고정**(`arg-eval-model-key`)과 `optional: true` 는 #10 의 알려진 한계 그대로입니다.
- 네이티브 provider SDK 경로는 두지 않습니다(게이트웨이로 충분하다는 이슈 방침).
- 가격표 자체의 정확성(provider 가 단가를 바꿨을 때)은 게이트웨이 설정 소유자의 책임입니다.

## 6. judge 교체 호환 smoke 기록 (2026-10-26)
**무엇을 했나**: Upstage 키로 `GET /v1/models` 를 조회해 쓸 수 있는 모델을 확인한 뒤(Solar 계열: solar-pro4/pro3/pro2, solar-mini4, solar-mini 등 — GPT·Claude 없음), **LiteLLM 없이 Upstage 엔드포인트에 직접**(`ARG_GATEWAY_URL=https://api.upstage.ai`) 같은 실행을 judge 만 바꿔 3번 돌렸습니다. 에이전트 `solar-mini4`, 프롬프트 `ci_full`, 합성 케이스 4건 × 1회, judge = `solar-pro4` / `solar-pro3` / `solar-mini`. 재현: `scripts/judge_smoke.py`(키는 환경변수 `ARG_GATEWAY_KEY`(예전 이름 `LITELLM_API_KEY`) 로만).

| judge | 종료 | judge 호출 | correctness | evidence | 비용 |
|---|---|---|---|---|---|
| solar-pro4 | 정상 | 8 | 1.0 | 1.0 (4건) | 모름(`unknown_price`) |
| solar-pro3 | 정상 | 8 | 1.0 | 1.0 (4건) | 모름 |
| solar-mini | 정상 | 8 | 1.0 | 1.0 (4건) | 모름 |

**확인된 것**
- 세 judge 모두 채점이 끝까지 완료되고(오류·재시도 실패 없음) 케이스마다 evidence 점수가 산출됨 → **judge 교체 시 채점 라이브러리와 호환됨**(이 범위에서).
- LiteLLM 이 없는 **직접 provider 호출**에서도 동작하고, 가격·헤더가 없어 에이전트 비용과 judge 비용이 모두 `null`/`unknown_price` 로 표시됨(0 으로 표시되지 않음) → 2절의 설명이 실제 호출에서도 맞음.
- 사용량: 에이전트 약 1,900 토큰 + judge 약 3,500~3,700 토큰 / 실행 × 3 ≈ 1.6만 토큰(비용은 소액).

**확인하지 못한 것(한계)**
- 점수가 같다는 보증이 **아닙니다**: 합성 케이스 4건이 쉬워 세 judge 모두 만점이라 judge 간 변별력·편향은 드러나지 않았습니다. 실제 데이터셋(승인 전)에서의 분포 차이는 미확인.
- 다른 회사 모델(GPT·Claude 등) 호출은 이 키로 불가해 하지 못했습니다. 다른 provider 키가 생기면 같은 스크립트로 `--base-url` 과 모델만 바꿔 돌리면 됩니다.
- LiteLLM 프록시를 거친 경로·Langfuse 연결(`--no-trace`)은 이 smoke 범위 밖입니다.

## 7. 환경변수 이름 (이슈 #81 Stage B)

Stage A(#87)가 코드 식별자를, 이 단계가 **환경변수**를 중립화했습니다. 예전 이름은 deprecated 별칭으로 계속 읽습니다.

| 예전 이름 (deprecated, 계속 읽음) | 새 이름 (권장) |
|---|---|
| `LITELLM_BASE_URL` | `ARG_GATEWAY_URL` |
| `LITELLM_API_KEY` | `ARG_GATEWAY_KEY` |
| `LANGFUSE_HOST` | `ARG_TRACE_HOST` |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_PROJECT_ID` | `ARG_TRACE_PUBLIC_KEY` / `ARG_TRACE_SECRET_KEY` / `ARG_TRACE_PROJECT_ID` |

- 둘 다 설정되어 있으면 **새 이름이 이깁니다.** 예전 이름의 빈 값(`LITELLM_BASE_URL=`)도 "설정됨"으로 봅니다(게이트웨이를 끄는 용도).
- 평가 Job 에는 새 이름(`ARG_GATEWAY_URL`, `ARG_GATEWAY_KEY`)으로 주입합니다. 같은 이미지가 예전 이름도 읽으므로 이미지와 차트를 섞어 배포해도 동작합니다.
- Helm values 키(`api.upstream.litellmBaseUrl`, `langfuseHost`)는 배포본과 연결되어 있어 **이름을 바꾸지 않았고**, 컨테이너 환경변수 이름만 새 이름으로 주입합니다.
- 이 단계에서 **하지 않은 것**: 결과 JSON 스키마 값(`langfuse_trace`, `litellm_header`, `runner: deepeval`), 기본 judge 값(`solar-pro4`), `arg/langfuse.py` 구현 모듈명, `x-litellm-*` HTTP 헤더.
- 검증 한계: 단위 시험과 로컬 k3d 에서 확인했고, Zadara 배포본 E2E 는 접근할 수 없어 확인하지 못했습니다.

## 8. 클러스터 안 LiteLLM 게이트웨이 (차트 `gateway.litellm`, 2026-11-20)

운영(Zadara)은 게이트웨이가 Upstage 직접 주소라 Solar 계열만 쓸 수 있고, 기본 교차 모델 `gpt-6-luna`(OpenAI)는 `unavailable` 이다(#257). 제공사를 더 붙이는 정해진 길은 **게이트웨이에서 모델을 등록**하는 것(4절)이라, 차트에 클러스터 안 LiteLLM 프록시 배포 옵션을 추가했다(이슈 #324 의 인프라 부분). **기본 꺼짐**이다.

- 켜면: LiteLLM `Deployment`·`Service`(`arg-litellm:4000`)·`ConfigMap`(model_list)·`NetworkPolicy` 가 생기고, `ARG_GATEWAY_URL` 과 API·평가 Job 의 네트워크 정책이 자동으로 이 서비스를 가리킨다. `api.upstream.litellmBaseUrl` 이나 `networkPolicy.gateway` 를 직접 주면 그 값이 우선한다.
- 보안: 비루트(65532), 읽기 전용 루트 파일시스템, 권한 전부 제거, 서비스 계정 토큰 없음, 들어오는 것은 ARG API 파드와 평가 Job 네임스페이스뿐, 나가는 것은 DNS 와 공인 HTTPS(제공사 API)뿐. 제공사 키·마스터 키는 Secret 에서만 읽고 차트에 값이 없다.
- 상태 없음(DB 없음): 모델은 `gateway.litellm.models` 로만 정한다. 화면에서 모델·제공사를 바꾸는 기능(이슈 #324 의 나머지)은 이 템플릿 범위 밖이다.

**켜는 절차**(값은 파일에서 읽고 셸 기록·채팅에 남기지 않는다):
1. 릴리스 네임스페이스에 Secret 두 개: `arg-litellm`(키 `master-key`: ARG 가 쓰는 게이트웨이 접근 키), `arg-litellm-provider-keys`(키 `UPSTAGE_API_KEY`, 쓰려면 `OPENAI_API_KEY`).
2. 평가 Job 네임스페이스(`arg-eval`)의 `arg-eval-model-key` 를 **같은 마스터 키 값**으로 맞춘다(Job 의 `ARG_GATEWAY_KEY`).
3. values: `gateway.litellm.enabled=true`, `gateway.litellm.image.digest=<고정 digest>`, OpenAI 를 쓰면 `gateway.litellm.providers.openai.enabled=true`, 교차 모델은 `evalJob.crossJudge=gpt-6-luna`(GitHub App 은 `api.githubApp.crossModel`).
4. **데이터 반출 확인**: OpenAI 를 켜면 평가 프롬프트·응답(CI 로그의 일부)이 OpenAI 로 전송된다. 허용할지 먼저 정한다.
5. 배포 뒤 #257 시나리오(Z4)를 다시 돌려 `cross_status` 가 `unavailable` 이 아니고 `judge_cross_calls > 0` 인지 확인한다(M4).

**이미지:** `ghcr.io/berriai/litellm`. 2026-11-20 에 `main-stable` 을 받았을 때의 digest 는 `sha256:81ce9f779284689bbd209a3b366060d5fc5140bf2d8b9725650f35e2409a2248` 이다(태그가 움직이므로 배포 때 다시 확인하고 digest 로 고정한다).

**확인한 것**(로컬 도커, 실제 키로 각각 소량 호출): (1) 차트가 만든 설정으로, 차트와 같은 보안 제약(`--read-only --user 65532 --cap-drop ALL --security-opt no-new-privileges`)에서 LiteLLM 이 정상 기동하고 `/health/liveliness`·`/health/readiness` 가 200, 키 없이 `/v1/models` 는 401. (2) 한 게이트웨이에서 `solar-pro4`·`solar-mini4`·`gpt-6-luna` 가 노출되고 ARG 의 모델 사전 검증이 셋 모두 통과. (3) `arg run --cross-judge gpt-6-luna` 로 `cross_status=ok`, `cross_same_provider=False`, luna 호출 2회.

**확인하지 못한 것:** 실제 클러스터(Zadara 단일 노드, 2 vCPU·4GiB)에서의 자원 여유와 기동, 쿠버네티스의 NetworkPolicy 가 이 규칙대로 동작하는지(차트 렌더 시험만 했다), 노드의 ghcr.io 이미지 pull, 실제 운영 키로의 장기 사용. 운영에는 적용하지 않았다.

