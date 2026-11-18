# SDK: 프롬프트 등록·호출 기록·PR 평가 진입점 (기록 모드)

D-28 에 따라 **기록 모드만** 있다. ARG 는 호출을 중계하지 않고 제공사 키를 보관하지 않는다. `arg.sdk.complete` 는 사용자 환경 변수의 키로 사용자 게이트웨이(또는 제공사)를 **직접** 부르고 그 호출을 기록한다. ARG 서버가 꺼져 있어도 호출은 정상 동작한다(기록은 로컬 파일이라 서버와 무관하다).

```python
import arg.sdk as arg

classify = arg.prompt("ci_classify", file="prompts/ci_classify.txt")   # 본문 지문이 바뀌면 새 버전(ci_classify@v2 ...)
out = arg.complete(classify, {"log": log_text}, model="solar-pro4")    # 사전 검증 -> 직접 호출 -> 기록
print(out.text, out.usage)

@arg.track(prompt="ci_classify", model="solar-pro4")                   # 이미 쓰는 LiteLLM·OpenAI SDK 함수는 감싸서 기록만 한다
def classify_with_my_stack(log): ...
```

| 기능 | 내용 |
|---|---|
| `arg.prompt(name, text=… / file=…)` | 본문 지문(`arg.versions.prompt_digest`)으로 버전을 붙인다. 같은 지문은 같은 버전. 이력은 기록 폴더의 `prompts.json`. `{{이름}}`·`{이름}` 자리는 값이 없으면 오류(빈 자리가 조용히 모델에 가지 않는다) |
| `arg.complete(...)` | 모델 사전 검증(`warn` 기본·`stop`·`off`) 뒤 `arg.common.call_llm` 로 호출. 프롬프트 이름·버전·지문, 요청 모델·응답 식별자, 입력·출력, 지연, 토큰, 비용(측정 또는 추정 표시)을 기록 |
| `@arg.track` | 함수의 입력·출력·지연·오류를 기록. 호출 방식을 바꾸지 않는다. 예외는 기록하고 다시 던진다 |
| 기록 | `ARG_SDK_RECORD_DIR`(기본 `./.arg/records`)의 `calls.jsonl`. 기록이 실패해도 사용자 호출은 예외 없이 동작하고 `Sink.dropped` 만 센다 |
| 가리기 | 입력·출력의 비밀값을 저장 전에 가린다(GitHub App 과 같은 `mask`). `ARG_SDK_STORE_IO=0` 이면 본문 없이 길이·지문만 |

환경 변수: `ARG_SDK_MODEL`(기본 모델), `ARG_SDK_PREFLIGHT`(`warn|stop|off`), `ARG_SDK_RECORD_DIR`, `ARG_SDK_STORE_IO`.

## 프레임워크·라이브러리 연결

| 대상 | 방법 | 확인 상태 |
|---|---|---|
| LiteLLM | `litellm.success_callback = [arg.sdk.litellm_success_callback]`, 호출에 `metadata={"arg_prompt": "ci_classify"}` | 시그니처·등록 방식·`kwargs` 의 `model`·`messages`·`response_cost`·`litellm_params.metadata` 는 LiteLLM 공식 문서에서 확인. **응답 본문·토큰을 `completion_response` 에서 읽는 방법과 `start_time` 타입은 문서에 없어** 값이 있을 때만 읽는 최선 노력이다(못 읽으면 필드를 비움). 실제 LiteLLM 으로 돌려 보지 않았다(시험은 가짜 객체) |
| 그 밖의 프레임워크(LangChain, LangGraph, Strands, AgentCore 등) | 각자의 콜백 안에서 `arg.sdk.record_call(model=..., input_text=..., output_text=..., ...)` 를 부른다 | 이 프레임워크들의 콜백 인터페이스는 **확인하지 않아** 전용 코드가 없다 |
| 직접 호출·임의 함수 | `@arg.track` 또는 `arg run --entry` | 구현·시험 완료 |

## PR 평가 진입점

```bash
arg run --ref head --entry myapp.classify:run --cases cases.jsonl --judge none --repeats 3 --out out/head.json
```

`def run(log: str) -> str` 를 케이스마다 호출한다. 함수 안에서 `arg.sdk.complete` 를 쓰면 호출의 토큰·비용·응답 모델이 케이스 결과에 합산된다. 다른 SDK 를 쓰면 토큰·비용은 '모름'으로 남는다(0 으로 두지 않는다). 이 함수는 **사용자가 자기 환경(CI 러너·로컬)에서** 실행하는 코드이고, ARG 서버는 사용자가 준 모듈을 실행하지 않는다. 시험(`tests/test_sdk.py`)에서 `--judge none` 으로 모델 호출 없이 끝까지 도는 것을 확인했다.

## 기록 읽기 (경로 3, D-30 축소 범위)

| 명령 | 내용 |
|---|---|
| `arg calls summary` | 호출 수·오류·지연 p50/p90·토큰·비용 |
| `arg calls changes` | 같은 이름 프롬프트의 지문 변경, 같은 요청 모델의 응답 식별자 변경을 시간순으로 표시(알림 없음, 보고서 항목) |
| `arg calls sample --n 50 --out cases.jsonl` | 기록에서 표본을 결정적으로 골라 케이스 파일로(라벨 없음). 입력 본문 저장이 꺼져 있으면 만들 수 없다 |

## 한계 (구현하지 않은 것)

- 기록의 **서버 업로드**와 대시보드 표시(O-2~O-5), **기간 비교 품질 평가**, 알림(D-30으로 제외)은 없다.
- LangChain·LangGraph·Strands·AgentCore 전용 연결부는 없다(콜백 인터페이스 미확인). `record_call`, `@arg.track`, `--entry` 로 감싸서 쓴다.
- HTTP·실행 명령 방식 연결부(6.1, D-3)는 없다(Python 진입점만).
- 사용자 저장소용 워크플로 템플릿(`templates/workflows/arg-pr-eval-entry.yml`)은 예시이고 실제 저장소에서 돌려 보지 않았다.
- 패키지 이름(D-16a)·PyPI 게시는 라이선스(#6) 확정 후라서 하지 않았다. 설치는 `pip install git+…`.
