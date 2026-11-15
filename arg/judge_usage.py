"""Judge usage of one run = main judge + cross judge. One definition shared by usage aggregation, the policy budget and
the compare report, so they cannot disagree. Unknown is None, never 0: a judge that ran but did not report tokens/cost
makes the total unknown."""
from __future__ import annotations


def judge_tokens(ev: dict) -> int | None:
    main = 0 if not ev.get("judge_calls") else ev.get("judge_tokens")
    cross = 0 if not ev.get("judge_cross_calls") else ev.get("judge_cross_tokens")
    return None if main is None or cross is None else main + cross


def judge_cost(ev: dict) -> float | None:
    main = 0.0 if not ev.get("judge_calls") else ev.get("judge_cost_usd")
    cross = 0.0 if not ev.get("judge_cross_calls") else ev.get("judge_cross_cost_usd")
    return None if main is None or cross is None else main + cross


def judge_calls(ev: dict) -> int:
    return (ev.get("judge_calls") or 0) + (ev.get("judge_cross_calls") or 0)
