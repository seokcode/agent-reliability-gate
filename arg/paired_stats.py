"""Paired non-inferiority statistics for base/head comparisons (#189). Pure functions, stdlib only, deterministic.

Both runs use the same cases, so the analysis is paired and the cluster is the case: a case is resampled together
with all of its repeats (we receive one mean per case, which is exactly the cluster summary).
Decision rule: pass if the one-sided lower confidence bound of (head - base) is strictly above -delta.
- repeats > 1 (or non-binary scores): percentile cluster bootstrap over per-case mean differences.
- repeats == 1 with 0/1 scores: the exact McNemar p-value is added for reference; the decision still uses the bootstrap bound
  on the discordant pairs.
"""
from __future__ import annotations

import math
import random

DEFAULT_CONFIDENCE = 0.95
DEFAULT_RESAMPLES = 2000
DEFAULT_SEED = 11
METHODS = ("within_noise", "paired_noninferiority")
EPS = 1e-9


def bootstrap_lower_bound(diffs, confidence=DEFAULT_CONFIDENCE, resamples=DEFAULT_RESAMPLES, seed=DEFAULT_SEED):
    """One-sided lower confidence bound (fraction units) of the mean of per-case differences, cluster = case."""
    n = len(diffs)
    if n == 0:
        raise ValueError("no paired cases")
    rnd = random.Random(seed)
    boots = sorted(sum(diffs[rnd.randrange(n)] for _ in range(n)) / n for _ in range(resamples))
    return boots[max(0, min(resamples - 1, int((1.0 - confidence) * resamples)))]


def _binom_cdf(k, n, p):
    return sum(math.comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k + 1))


def mcnemar_exact(n_worse, n_better):
    """Exact McNemar test on discordant pairs. Returns two-sided p-value (1.0 when there are no discordant pairs)."""
    n = n_worse + n_better
    if n == 0:
        return 1.0
    k = min(n_worse, n_better)
    return min(1.0, 2.0 * _binom_cdf(k, n, 0.5))


def exact_lower_proportion(successes, n, confidence=DEFAULT_CONFIDENCE):
    """One-sided Clopper-Pearson lower bound for a binomial proportion (bisection, no scipy)."""
    if n == 0 or successes == 0:
        return 0.0
    alpha, lo, hi = 1.0 - confidence, 0.0, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2.0
        # P(X >= successes | p=mid) rises with p; the bound is where it equals alpha
        if 1.0 - _binom_cdf(successes - 1, n, mid) > alpha:
            hi = mid
        else:
            lo = mid
    return lo


def mcnemar_lower_bound(n_worse, n_better, n_pairs, confidence=DEFAULT_CONFIDENCE):
    """Lower bound (fraction units) of the paired accuracy difference from discordant pairs, conditional on their count."""
    nd = n_worse + n_better
    if nd == 0:
        return 0.0
    p_low = exact_lower_proportion(n_better, nd, confidence)
    return (2.0 * p_low - 1.0) * nd / n_pairs


def noninferiority(base_rates, head_rates, delta_pp, repeats, confidence=DEFAULT_CONFIDENCE,
                   resamples=DEFAULT_RESAMPLES, seed=DEFAULT_SEED):
    """Non-inferiority verdict from per-case mean scores (aligned lists, fractions in [0, 1]).

    Returns a dict: method, n_cases, change_pp, lower_pp, passed (lower > -delta), plus mcnemar_p when applicable.
    Pass iff the lower bound is >= -delta (an all-identical comparison has lower = change).
    """
    diffs = [h - b for b, h in zip(base_rates, head_rates)]
    n = len(diffs)
    if n == 0:
        return {"method": "none", "n_cases": 0, "change_pp": None, "lower_pp": None, "passed": None}
    change = 100.0 * sum(diffs) / n
    binary = all(abs(v) < EPS or abs(v - 1.0) < EPS for v in (*base_rates, *head_rates))
    out = {"n_cases": n, "change_pp": change, "confidence": confidence, "delta_pp": delta_pp}
    # Decision bound is always the paired cluster bootstrap: with a fixed seed, making any case better can only raise every
    # resampled mean, so the verdict is monotone in improvements. The McNemar bound conditional on the discordant count is
    # not (one extra improvement could turn pass into fail), so McNemar is reported as a supplementary p-value only (#300 review).
    lower = 100.0 * bootstrap_lower_bound(diffs, confidence, resamples, seed)
    out.update(method="paired_cluster_bootstrap", resamples=resamples, seed=seed)
    if repeats == 1 and binary:
        worse = sum(1 for d in diffs if d < -EPS)
        better = sum(1 for d in diffs if d > EPS)
        out.update(n_worse=worse, n_better=better, mcnemar_p=mcnemar_exact(worse, better))
    # One rule for every case (no degenerate branch): with lower >= -delta an improvement can never flip pass to fail, even at delta 0
    passed = lower >= -delta_pp - EPS
    out.update(lower_pp=lower, passed=passed)
    return out
