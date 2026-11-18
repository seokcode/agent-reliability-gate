"""ARG 자체 프롬프트 패키지(계획서 8-3, 안건 3·4, D-28: **기록 모드만**).

```python
import arg.sdk as arg

classify = arg.prompt("ci_classify", file="prompts/ci_classify.txt")      # 본문 지문으로 버전이 자동으로 붙는다(변경 감지)
out = arg.complete(classify, {"log": log_text}, model="solar-pro4")        # 사전 검증 -> 사용자 게이트웨이로 직접 호출 -> 기록
print(out.text)

@arg.track(prompt="ci_classify")                                           # 이미 쓰는 LiteLLM·OpenAI SDK 함수는 감싸서 기록만 한다
def classify_with_my_stack(log): ...
```

- ARG 는 제공사 키를 보관하지 않는다. 키는 환경 변수로만 받는다(D-28). 호출은 사용자 코드가 자기 게이트웨이를 직접 부른다.
- 기록은 로컬 JSONL(`ARG_SDK_RECORD_DIR`, 기본 `./.arg/records`)에 쌓는다. 기록이 실패해도 **사용자 호출은 예외 없이 정상 동작**하고 버린 건수만 센다.
- 입력·출력은 저장 전에 비밀값을 가리고(`arg.github_app.logs.mask` 와 같은 함수), `ARG_SDK_STORE_IO=0` 이면 본문 없이 길이·지문만 남긴다.
- 서버로의 업로드와 기간 비교 품질 평가는 이 패키지에 없다(계획 P9-1 중 아직 안 한 부분). 기록을 읽어 표본 데이터셋으로 바꾸는 것은 `arg calls sample`.
"""
from .client import Completion, complete, configure
from .prompts import Prompt, prompt
from .sink import Sink, get_sink
from .integrations import litellm_success_callback, record_call
from .track import track

__all__ = ["Completion", "Prompt", "Sink", "complete", "configure", "get_sink", "litellm_success_callback", "prompt", "record_call", "track"]
