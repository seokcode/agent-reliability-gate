"""upstream(모델 게이트웨이·trace 저장소·평가 라이브러리) 경계. 현재 구현체는 LiteLLM 프록시·Langfuse·DeepEval 이다. API 계층은 이 패키지의 인터페이스만 쓴다.

허용 목록(allowlist) — ARG 가 쓰는 upstream 기능만 여기에 둔다:
- LiteLLM: 모델 호출(`arg.common.call_llm`, 프록시 URL 은 선택 설정), 프록시 liveliness 확인, 모델 가격 등록 여부.
- Langfuse: trace URL 생성, trace 존재 확인, score 적재, 사람 검토 큐 적재. 설정하지 않으면 NullTraceStore 가 아무것도 하지 않고
  핵심 기능(실행·비교·결정)은 그대로 동작한다.
- DeepEval: arg/runner.py 의 평가 실행기에서만 import 한다(Confident AI SaaS 계정 없이 동작, 텔레메트리 끔).
upstream 소스는 복사하지 않는다. 직접 import 금지 규칙은 tests/test_import_boundary.py 가 검사한다.
"""
