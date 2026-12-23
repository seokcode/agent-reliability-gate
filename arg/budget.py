"""실행 중 예산 상한(가드). 평가 실행기가 모델을 부르기 전에 확인해, 상한을 넘으면 더 부르지 않고 멈춘다.

범위와 한계(숨기지 않는다)
- 이것은 **ARG 평가 실행 한 번의 상한**이다. 팀·기간별 영구 예산이나 운영 트래픽 차단이 아니다(그건 게이트웨이/#24/#48).
- 병렬 호출 때문에 상한을 **조금 넘길 수 있다**(최대 워커 수 x 호출 1회분). 사후 검사는 정책의 budget 규칙과 `arg usage --check` 가 한다.
- 비용 상한은 가격이 등록된 모델에서만 쓸 수 있다. 가격을 모르면 0원으로 취급하지 않고 시작 전에 거부한다.
- 판정 모델(judge) 호출은 이 가드가 세지 않는다(에이전트 호출만). 합계 검사는 정책 budget 이 judge 분까지 더해서 한다."""
from __future__ import annotations

import threading


class BudgetExceeded(RuntimeError):
    pass


class BudgetGuard:
    def __init__(self, max_cost_usd: float | None = None, max_tokens: int | None = None):
        for name, v in (("max_cost_usd", max_cost_usd), ("max_tokens", max_tokens)):
            if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0):
                raise ValueError(f"{name} 는 0 보다 커야 한다")
        self.max_cost, self.max_tokens = max_cost_usd, max_tokens
        self.cost, self.tokens, self.calls = 0.0, 0, 0
        self._lock = threading.Lock()

    @property
    def active(self) -> bool:
        return self.max_cost is not None or self.max_tokens is not None

    def check(self) -> None:
        """다음 호출 전에 부른다. 이미 상한 이상이면 BudgetExceeded."""
        with self._lock:
            if self.max_tokens is not None and self.tokens >= self.max_tokens:
                raise BudgetExceeded(f"토큰 상한 {self.max_tokens:,} 에 도달했다(사용 {self.tokens:,}, 호출 {self.calls}회)")
            if self.max_cost is not None and self.cost >= self.max_cost:
                raise BudgetExceeded(f"비용 상한 ${self.max_cost:g} 에 도달했다(사용 ${self.cost:.6f}, 호출 {self.calls}회)")

    def add(self, prompt_tokens: int | None, completion_tokens: int | None, cost: float | None) -> None:
        with self._lock:
            self.calls += 1
            if prompt_tokens is not None and completion_tokens is not None:
                self.tokens += int(prompt_tokens) + int(completion_tokens)
            elif self.max_tokens is not None:
                raise BudgetExceeded("토큰 상한이 있는데 이 호출의 토큰 수를 알 수 없다(--entry 함수가 arg.sdk.complete 를 쓰지 않음?)")
            if self.max_cost is not None:
                if cost is None:
                    raise BudgetExceeded("비용 상한이 있는데 이 호출의 비용을 알 수 없다(가격 미등록?)")
                self.cost += float(cost)
