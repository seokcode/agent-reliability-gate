"""Project monthly budget check before a cluster run starts (#48). Pure functions; the API supplies the numbers.

Estimate = cases x repeats x (agent call + judge calls + cross-judge calls) x tokens per call x configured price.
Token assumptions are per-call averages measured on Zadara on 2026-11-16 (issues #254-#257: 72 agent calls,
144 judge calls per run). Cross judging is counted for every case (upper bound) so the check errs on blocking.
Unknown price -> no estimate -> the run is refused while a budget is set (cost is never assumed to be 0).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from . import prices as ac

AGENT_TOKENS = (385, 41)          # prompt, completion per agent call (measured)
JUDGE_TOKENS = (350, 82)          # per judge call; 432 total measured, split assumed
JUDGE_CALLS_PER_CASE = 2          # GEval: criteria steps + score (measured 144 calls / 72)


@dataclass(frozen=True)
class BudgetCheck:
    allowed: bool
    reason: str
    estimate_usd: float | None
    spent_usd: float
    unknown_runs: int


def month_start(now: dt.datetime) -> dt.datetime:
    """Budget period: calendar month in UTC. Spend 'resets' because only runs since this instant are summed."""
    now = now.astimezone(dt.timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def estimate_run(n_cases: int, repeats: int, model: str, judge: str | None, cross_judge: str | None) -> float | None:
    calls = n_cases * repeats
    agent = ac.estimate_cost(model, *AGENT_TOKENS)
    if agent is None:
        return None
    total = agent * calls
    if judge and judge != "none":
        j = ac.estimate_cost(judge, *JUDGE_TOKENS)
        if j is None:
            return None
        total += j * JUDGE_CALLS_PER_CASE * calls
        if cross_judge and cross_judge != "none":
            x = ac.estimate_cost(cross_judge, *JUDGE_TOKENS)
            if x is None:
                return None
            total += x * JUDGE_CALLS_PER_CASE * calls
    return total


def check(budget_usd: float | None, spent_usd: float, unknown_runs: int, estimate_usd: float | None) -> BudgetCheck:
    if budget_usd is None:
        return BudgetCheck(True, "", estimate_usd, spent_usd, unknown_runs)
    if estimate_usd is None:
        return BudgetCheck(False, "예산이 설정돼 있는데 이 실행의 비용을 추정할 수 없다(모델 단가 미설정, arg/prices.yaml). "
                                  "비용을 0 으로 보지 않는다", None, spent_usd, unknown_runs)
    if spent_usd + estimate_usd > budget_usd:
        return BudgetCheck(False, f"월 예산 ${budget_usd:g} 초과 예상: 이번 달 사용 ${spent_usd:.4f} + 이 실행 추정 ${estimate_usd:.4f}",
                           estimate_usd, spent_usd, unknown_runs)
    return BudgetCheck(True, "", estimate_usd, spent_usd, unknown_runs)
