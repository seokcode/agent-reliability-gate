# OpenTelemetry GenAI 시맨틱 규약 대응표 (이슈 #197)

확인일: **2026-11-16**. 근거는 OpenTelemetry 공식 저장소와 공식 사이트, 그리고 이 저장소의 `arg/api/telemetry.py`입니다. 원문은 요약했고 30단어 이상 옮기지 않았습니다.

## 1. 요약

- ARG가 지금 내보내는 OTLP trace에는 `gen_ai.*` 속성이 **하나도 없습니다.** 요청마다 HTTP 서버 span 하나를 만들 뿐이고, 이는 안정(Stable) 단계의 HTTP 규약과 맞습니다. ARG의 API 서버는 GenAI 클라이언트가 아니므로 이 span에 `gen_ai.*`를 붙이는 것은 규약 취지와 맞지 않습니다.
- GenAI 규약은 **아직 개발(Development) 단계**입니다. 레지스트리의 `gen_ai.*` 속성 85개가 모두 Development이고 Stable은 0개입니다. 이름과 구조는 바뀔 수 있습니다.
- 규약은 메인 저장소에서 **별도 저장소로 이전**되었습니다. 예전 주소를 북마크했다면 낡은 안내를 보게 됩니다.
- ARG는 모델 호출·토큰·프롬프트 버전·판정 점수를 결과 JSON에 이미 기록하므로, 원하면 평가 Job을 계측해 매핑할 수 있습니다(§4). 지금은 하지 않으며 이 문서는 구현을 바꾸지 않습니다.
- 본문을 보내지 않는 ARG 원칙은 규약과 충돌하지 않습니다. 본문 속성이 모두 Opt-In이기 때문입니다. 충돌 위험이 있는 속성은 §6에 따로 적었습니다.

## 2. 규약의 현재 버전과 안정성

| 항목 | 확인 결과 | 출처 | 확인일 |
|---|---|---|---|
| 규약 위치 | GenAI 규약은 `open-telemetry/semantic-conventions`에서 `open-telemetry/semantic-conventions-genai`로 옮겨졌다. 메인 저장소의 `docs/gen-ai/` 페이지는 이전 안내만 남은 상태다 | <https://github.com/open-telemetry/semantic-conventions/blob/main/docs/gen-ai/README.md> | 2026-11-16 |
| 공식 사이트 | `opentelemetry.io/docs/specs/semconv/gen-ai/`와 하위 페이지도 같은 이전 안내만 보여 준다 | <https://opentelemetry.io/docs/specs/semconv/gen-ai/> | 2026-11-16 |
| 새 저장소 | 2026-05-05 생성, Apache-2.0, 마지막 push 2026-11-13, 별 542 | <https://github.com/open-telemetry/semantic-conventions-genai> | 2026-11-16 |
| 버전 | 매니페스트의 스키마 URL은 `https://opentelemetry.io/schemas/gen-ai-dev/1.42.0-dev`이고 `stability: development`다. 릴리스 문서는 개발 채널 태그를 `vX.Y.Z-dev` 형식으로 정한다. **GitHub Releases와 태그는 0건**이고(API 확인), README의 "Schema URL"은 TODO다 | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/model/manifest.yaml>, <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/RELEASING.md> | 2026-11-16 |
| 코어 규약 의존 | 매니페스트가 코어 규약 `v1.45.0`(스키마 `https://opentelemetry.io/schemas/1.45.0`)에 고정되어 있다. 코어 `v1.45.0`은 2026-11-02 릴리스(최신) | <https://github.com/open-telemetry/semantic-conventions/releases/tag/v1.45.0> | 2026-11-16 |
| 문서 상태 | GenAI 문서 README의 상태는 Development다. 레지스트리 `gen_ai.*` 페이지의 속성 85개가 모두 Development 배지이고(값 목록까지 합쳐 배지 139개 전부 Development) Stable·RC·Beta는 0개다 | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/README.md>, <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/registry/attributes/gen-ai.md> | 2026-11-16 |
| 최근 변경 | 마지막 커밋 2026-11-06. 이벤트 문서는 2026-11-02에 바뀌었다. 활발히 바뀌는 중이다 | <https://github.com/open-telemetry/semantic-conventions-genai/commits/main> | 2026-11-16 |
| 구버전 전환 장치 | 이전에 쓰이던 `OTEL_SEMCONV_STABILITY_OPT_IN` 같은 전환 설정은 새 저장소의 규범 문서에서 찾지 못했다(저장소 코드 검색에는 참조 시나리오 설정 파일 한 곳만 나왔다). 현재 전환 방식은 **미확인** | <https://github.com/open-telemetry/semantic-conventions-genai> | 2026-11-16 |

규약이 다루는 신호(새 저장소 문서 목록 기준): 클라이언트 추론 span(`gen_ai.client.inference`), 임베딩, 도구 실행(`execute_tool`), 검색(retrieval), 에이전트 호출(`invoke_agent`), 이벤트, 예외, 메트릭, 실시간 스트리밍, 공급자별(OpenAI·Anthropic·Bedrock·Azure AI Inference), MCP, A2A. 평가 결과 이벤트 `gen_ai.evaluation.result`도 있다. 출처: <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/README.md> (확인일 2026-11-16).

**결론:** 지금 이 규약에 맞춰 ARG 출력을 고정하면 규약이 바뀔 때마다 따라가야 합니다. 안정 단계가 아니므로 호환을 약속하는 문구는 쓰지 마세요.

## 3. ARG가 오늘 내보내는 것

근거: `arg/api/telemetry.py` (읽은 시점의 `main`).

| 신호 | 내용 | 코드 위치 |
|---|---|---|
| trace span | 요청마다 1개. kind `SERVER`. 이름은 `{METHOD} {route 템플릿}`(매칭 실패 시 `{METHOD} unmatched`) | `TelemetryMiddleware.__call__` |
| span 속성 | `http.request.method`, `http.route`, `http.response.status_code`, `arg.project`(slug), `arg.run_id` | 같음 |
| span 상태 | 응답 코드 500 이상이면 ERROR. `error.type` 속성은 설정하지 않는다 | 같음 |
| Resource | `service.name`(기본 `arg-api`, `OTEL_SERVICE_NAME`으로 변경), `service.version` | `tracer_provider_from_env` |
| 계측 범위 이름 | tracer `arg.api`, 버전 `0.1.0` | `Telemetry.__init__` |
| 전송 | OTLP/HTTP, `OTEL_EXPORTER_OTLP_ENDPOINT`가 있을 때만. 기본은 꺼짐 | `tracer_provider_from_env` |
| 로그 | stdout JSON: event, method, route, status, duration_ms, project, run_id, request_id, trace_id | `JsonFormatter` |
| 지표 | Prometheus 직접 노출(OTel 메트릭 SDK 아님): `arg_api_requests_total`, `arg_api_request_seconds`, `arg_eval_runs_total`, `arg_eval_run_seconds`, `arg_gate_decisions_total`, `arg_build_info` | `Telemetry` |
| 넣지 않는 것 | 프롬프트·응답 본문, 토큰(인증), 요청 본문, 쿼리 문자열, 사용자 식별자 | 모듈 docstring |

ARG 코드에서 span을 만드는 곳은 이 미들웨어 한 곳뿐입니다(`start_as_current_span` 검색 결과). 모델 호출, 판정 호출, 평가 케이스 처리에는 span이 없습니다.

## 4. 매핑 표

### 4.1 오늘 내보내는 것 → 규약

| ARG가 내보내는 것 | 대응 규약 | 규약 안정성 | 판단 |
|---|---|---|---|
| span kind `SERVER`, 이름 `{METHOD} {route}` | HTTP 서버 span 규칙(이름 `{method} {target}`, target은 낮은 cardinality) | Stable | **일치.** `gen_ai.*`가 아닌 HTTP 규약이다 |
| `http.request.method` | `http.request.method` | Stable | 일치 |
| `http.route` | `http.route` | Stable | 일치 |
| `http.response.status_code` | `http.response.status_code` | Stable | 일치 |
| `service.name`, `service.version` | `service.name`, `service.version` | Stable | 일치 |
| 500 이상 → span ERROR | 오류 기록 규칙 | HTTP 기록 문서는 Development 표기가 섞여 있음 | 부분: 상태만 설정하고 `error.type`은 빠져 있다 |
| `arg.project`, `arg.run_id` | 해당 규약 없음 | — | **커스텀 속성**으로 유지. `arg.` 접두사라 규약과 충돌하지 않는다 |
| 로그의 `trace_id`, `request_id` | 로그-trace 상관은 OTel 로그 데이터 모델 영역 | — | 이 문서 범위 밖 |
| Prometheus `arg_api_request_seconds` 등 | OTel HTTP 서버 지표 `http.server.request.duration` | Stable(HTTP 지표 문서에 존재) | **미대응.** 이름·단위·라벨 체계가 다른 별도 Prometheus 지표다 |
| `arg_eval_runs_total`, `arg_eval_run_seconds`, `arg_gate_decisions_total` | 해당 규약 없음 | — | 앱 도메인 지표. GenAI 지표(`gen_ai.client.inference.duration` 등)는 모델 호출용이라 맞지 않는다 |

### 4.2 ARG가 이미 기록하는 데이터 → `gen_ai.*` (현재 미방출)

ARG의 결과 JSON·API에 있는 값을 규약 속성에 대응시킨 것입니다. 이 값들을 span으로 내보내는 코드는 **없습니다.** 속성의 요구 수준(Required/Conditionally Required/Recommended/Opt-In)은 `gen_ai.client.inference` 기준입니다.

| ARG 데이터(출처) | 대응 속성 | 요구 수준 | 비고 |
|---|---|---|---|
| 에이전트 모델 이름 `run.agent.model` | `gen_ai.request.model` | Conditionally Required | `docs/versions.md` |
| 응답 식별자 `run.agent.response_models` | `gen_ai.response.model` | Recommended | 호출마다 하나인 값이라 집계 목록과 모양이 다르다 |
| 요청 매개변수 `run.agent.params`(temperature, max_tokens) | `gen_ai.request.temperature`, `gen_ai.request.max_tokens` | Recommended | ARG는 요청값과 **실제로 보낸 값**(`sent_params`)이 다를 수 있어 둘을 나눠 기록한다. 규약은 요청 설정 하나만 정의한다 |
| 호출당 토큰(게이트웨이 응답) | `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens` | Recommended | 결과에는 집계로 있고 호출별 값이 남는지는 **미확인** |
| 출력 상한 잘림(`truncated_rate`의 원천) | `gen_ai.response.finish_reasons`(`length` 등) | Recommended | 호출별 finish_reason을 저장하는지는 **미확인**(요약 비율만 확인) |
| 게이트웨이(LiteLLM) | `gen_ai.provider.name` | Required | 규약상 well-known 목록에 `litellm`이 없다. 목록에 없으면 사용자 정의 값을 써도 된다. 게이트웨이가 다른 공급자로 중계하면 값이 실제 업스트림과 다를 수 있다고 규약이 인정한다 |
| 평가 호출의 종류 | `gen_ai.operation.name`(예: `chat`) | Required | |
| 프롬프트 이름·버전(`docs/versions.md`, `docs/prompts.md`) | `gen_ai.prompt.name`, `gen_ai.prompt.version` | Conditionally Required(이름), Conditionally Required(버전) | 프롬프트 템플릿을 쓸 때 해당. Development |
| 시드 | `gen_ai.request.seed` | Conditionally Required(요청에 시드가 있을 때) | ARG의 시드는 **케이스 생성용**이지 모델 호출 시드가 아니다. 혼동 주의 |
| 판정 모델의 케이스별 점수(correctness, evidence 등) | 이벤트 `gen_ai.evaluation.result`: `gen_ai.evaluation.name`(Required), `gen_ai.evaluation.score.value`, `gen_ai.evaluation.score.label` | 이벤트는 Recommended | 이 이벤트는 개별 GenAI 응답의 평가 결과에 붙이도록 정의돼 있다. 케이스별 점수는 맞고, **실행 전체의 집계 지표와 게이트 결정(pass/warn/fail/not_ready)은 맞지 않는다** |
| 에이전트 호출 | `invoke_agent {gen_ai.agent.name}` span, `gen_ai.agent.*` | — | ARG가 평가하는 "에이전트"는 프롬프트+모델 호출이며 ARG가 호출 span을 만들지 않는다 |
| 도구 사용(`tool_usage`) | `execute_tool {gen_ai.tool.name}` span | — | `tool_usage` 지표는 비교 경로 밖이고 ARG가 평가하는 에이전트는 도구를 쓰지 않는다(`docs/metrics-decision-map.md`) |

## 5. 미대응·누락 목록

규약에 있고 ARG에 없거나, ARG에 있고 규약에 없는 것입니다.

**규약에 있는데 ARG가 내보내지 않는 것**
1. 모든 `gen_ai.*` span: 모델 호출(`gen_ai.client.inference`), 판정 호출, 교차 판정 호출, 도구 실행, 에이전트 호출.
2. `gen_ai.evaluation.result` 이벤트. ARG의 평가는 결과 JSON·DB에만 있고 OTLP에는 없다.
3. GenAI 지표(`gen_ai.client.inference.duration`, 토큰 사용량 지표 등).
4. `error.type`(HTTP span 오류 시). 현재는 span 상태만 설정한다.
5. OTel 메트릭 SDK 기반 HTTP 서버 지표(`http.server.request.duration`). 지금은 Prometheus 클라이언트로 직접 노출한다.
6. `server.address`/`server.port`(게이트웨이 주소). 의도적 누락일 수 있다(§6).

**ARG에 있는데 규약에 없는 것**
7. 게이트 결정(pass/warn/fail/not_ready)과 지표별 비교 결과, 승인 상태, 데이터셋 지문, 비교 불가 사유. 규약에 대응 항목이 없다. 커스텀 `arg.*` 속성으로 두는 것이 맞다.
8. 요청값과 실제 전송값의 차이(`sent_params`, `applied_tweaks`), 판정 모델 식별자 비교(`comparable`). 규약에 없다.
9. 출력 잘림 비율, 형식 오류 비율 같은 **점수 신뢰도 신호.** `finish_reasons`로 일부 복원할 수 있으나 규약이 이를 신뢰도 신호로 정의하지는 않는다.
10. 비용(USD). `gen_ai.*` 레지스트리에서 비용·가격 속성을 찾지 못했다(검색 결과 없음).

**확인하지 못한 것**
11. 실제 OTLP 수집기가 규약 속성이 포함된 span을 어떻게 보여 주는지(수집기·백엔드별 규약 지원). 이 저장소는 인메모리 exporter로 span 내용만 시험했다(`docs/monitoring.md`).
12. 호출별 finish_reason과 토큰 값의 저장 여부(§4.2).

## 6. 개인정보·본문 미전송 원칙과의 충돌 여부

ARG 원칙: 프롬프트·응답 본문, 사용자 식별자, 쿼리 문자열을 telemetry에 넣지 않는다(`arg/api/telemetry.py` 모듈 설명, `docs/monitoring.md`).

| 규약 속성 | 규약 요구 수준 | 충돌? | 이유 |
|---|---|---|---|
| `gen_ai.input.messages`, `gen_ai.output.messages`, `gen_ai.system_instructions`, `gen_ai.tool.definitions`, `gen_ai.tool.call.arguments`, `gen_ai.tool.call.result` | Opt-In | **충돌 없음** | 기본으로 켜지 않는 속성이고, 규약이 사용자·PII가 들어갈 수 있다고 경고한다. ARG는 켜지 않으면 된다 |
| `gen_ai.input.messages_ref` 등 `*_ref`(외부 저장소 URI) | Opt-In | 주의 | 규약 스스로 URI가 저장소 정보를 드러낼 수 있다고 경고한다. ARG는 쓰지 않는다 |
| `gen_ai.prompt.variable` | Opt-In | **충돌 가능** | 프롬프트 템플릿에 넣은 변수 값이라 케이스 입력이 그대로 들어간다. 금지 |
| `gen_ai.evaluation.explanation` | Recommended | **충돌 가능** | 판정 모델의 설명에는 로그·에이전트 출력 인용이 섞인다(ARG 판정은 근거 줄 인용을 요구한다). 이벤트를 만든다면 이 속성은 빼야 한다. 권장 수준이라도 따를 의무는 없다 |
| `gen_ai.conversation.id` | Conditionally Required(해당 시) | 주의 | 세션·사용자 식별자로 쓰이면 ARG의 "사용자 식별자 없음" 원칙에 걸린다. ARG는 평가 실행에서 쓸 필요가 없다 |
| `server.address`, `server.port` | Recommended | 주의 | 게이트웨이 내부 주소가 드러난다. ARG는 같은 이유로 `x-litellm-model-api-base`를 기록하지 않는다(`docs/versions.md`) |
| `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.provider.name`, 토큰 수, `finish_reasons`, `gen_ai.prompt.name/version` | Recommended 등 | 충돌 없음 | 본문이 아니고 식별자·수치다. `gen_ai.prompt.name`이 고객 내부 프롬프트 이름을 드러낼 수 있으니 이름 규칙은 확인 필요 |

**결론:** 규약 자체는 ARG 원칙과 충돌하지 않습니다. 지켜야 할 것은 "Opt-In 본문 속성을 켜지 않고, `gen_ai.evaluation.explanation`·`gen_ai.prompt.variable`·`server.address`를 내보내지 않는" 세 가지입니다.

## 7. 권고 (결정 전 제안)

이 문서는 구현을 바꾸지 않습니다. 필요해지면 다음 순서를 제안합니다.

1. **API 요청 span에는 `gen_ai.*`를 붙이지 않는다.** 지금 HTTP 규약 준수 상태를 유지한다.
2. **`error.type` 추가**(Stable)는 작고 안전한 개선 후보다. 별도 이슈로 다룬다.
3. GenAI 매핑이 필요하면 **평가 Job의 모델 호출을 별도 span으로 계측**하되, 속성은 §4.2의 비본문 항목만 쓰고 기능 플래그로 켠다. 스키마 `gen-ai-dev/1.42.0-dev`가 바뀔 수 있으므로 문서에 어느 규약 버전을 따르는지 적는다.
4. `gen_ai.evaluation.result`는 케이스별 점수에만 쓰고, 게이트 결정은 `arg.*` 커스텀 속성으로 둔다.
5. 안정 단계(Stable 배지)가 생기기 전에는 "OTel GenAI 규약 준수"라고 홍보하지 않는다.

## 8. 한계

- 규약 문서는 생성 파일(레지스트리 표)과 사람이 쓴 본문을 읽었고, 속성 이름·요구 수준·상태는 2026-11-16 시점 `main` 기준이다. 그 사이 바뀔 수 있다.
- `gen_ai.client.inference` 기준으로 요구 수준을 적었다. 에이전트·도구·임베딩 span은 요구 수준이 다르다.
- ARG의 호출별 데이터 보존 여부는 코드·문서에서 확인한 범위만 적었고 확인하지 못한 곳은 "미확인"으로 표시했다.
- OTLP 수집기 연동은 시험하지 않았다.
