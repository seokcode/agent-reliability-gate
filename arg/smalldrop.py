"""작은 정확도 하락을 fail 이 아니라 warn 으로 낮추는 판단(정책 `small_drop`). 모델 호출 없음, 표준 라이브러리만.

배경(2026-11-14 퇴행 주입 테스트, reports/04): 정확도가 -2~-4%p 움직이는 구간은 케이스 100건으로는 진짜 하락인지 표본 흔들림인지
가를 수 없다. 또 건수가 아주 적은 라벨(1~4건) 하나가 바뀌면 라벨 평균(correctness_macro)이 크게 움직여 단독으로 fail 이 났다.
그래서 "확실한 하락만 fail, 애매한 하락은 warn(사람이 보라)"로 나눈다.

판단 규칙(품질 규칙이 흔들림 범위 밖에서 위반됐을 때만 호출된다)
- correctness: 케이스 단위로 짝지은(base·head 같은 케이스) 부트스트랩 신뢰구간의 상한이 0 미만이면 확실한 하락 -> fail 유지.
  상한이 0 이상이면 우연일 수 있는 하락 -> warn. 하락폭이 always_fail_drop_pp 이상이면 신뢰구간과 무관하게 fail.
- correctness_macro: 케이스가 min_label_cases 건 이상인 라벨만 모아 다시 평균낸다. 그 값이 규칙 한도를 넘으면 fail 유지,
  아니면(소표본 라벨 때문에 튄 것) warn.
- 케이스별 자료가 없거나 요약 지표와 맞지 않으면(옛 결과·요약만 있는 fixture) 판단하지 않고 기존 규칙(fail)을 그대로 쓴다.
"""
from __future__ import annotations

import random
from functools import lru_cache

DEFAULTS = {
    "enabled": False,
    "metrics": ["correctness", "correctness_macro"],
    "confidence": 0.95,
    "resamples": 2000,
    "seed": 11,
    "min_cases": 30,           # 짝지은 케이스가 이보다 적으면 신뢰구간을 믿지 않고 기존 규칙을 쓴다
    "min_label_cases": 10,     # 라벨별 평균에 단독 근거로 쓰려면 이 라벨의 케이스가 최소 이만큼 필요
    "always_fail_drop_pp": 10.0,
}
KEYS = set(DEFAULTS)
CONSISTENCY_PP = 1.0           # 케이스별 자료에서 다시 구한 변화량이 요약 지표와 이만큼 넘게 다르면 자료를 믿지 않는다


def normalize(cfg) -> dict:
    """정책 파일의 small_drop 매핑을 검증해 기본값과 합친다. 없으면 비활성."""
    from .policy import PolicyError, QUALITY_METRICS
    if cfg is None:
        return dict(DEFAULTS)
    if not isinstance(cfg, dict) or set(cfg) - KEYS:
        raise PolicyError(f"small_drop 은 {sorted(KEYS)} 만 가진 매핑이어야 한다")
    out = dict(DEFAULTS, **cfg)
    if not isinstance(out["enabled"], bool):
        raise PolicyError("small_drop.enabled 는 true/false")
    m = out["metrics"]
    if not isinstance(m, list) or not all(x in QUALITY_METRICS for x in m):
        raise PolicyError("small_drop.metrics 는 품질 지표 이름의 목록이어야 한다")
    for k, lo, hi in (("confidence", 0.5, 0.999), ("resamples", 100, 20000), ("min_cases", 1, 10**6), ("min_label_cases", 1, 10**6)):
        v = out[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise PolicyError(f"small_drop.{k} 는 {lo}~{hi} 범위의 숫자여야 한다")
    v = out["always_fail_drop_pp"]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
        raise PolicyError("small_drop.always_fail_drop_pp 는 0 보다 큰 숫자여야 한다")
    if isinstance(out["seed"], bool) or not isinstance(out["seed"], int):
        raise PolicyError("small_drop.seed 는 정수여야 한다")
    return out


def _pairs(cases_diff):
    return [(d["base_correct_rate"], d["head_correct_rate"], d.get("category"))
            for d in (cases_diff or []) if d.get("base_correct_rate") is not None and d.get("head_correct_rate") is not None]


def paired_ci(diffs: list[float], confidence: float, resamples: int, seed: int) -> tuple[float, float]:
    """케이스별 (head-base) 차이 평균의 부트스트랩 신뢰구간(비율 단위). 같은 입력·seed 면 같은 값."""
    return _paired_ci(tuple(diffs), confidence, resamples, seed)


@lru_cache(maxsize=8192)       # 임계값 보정(arg policy calibrate)이 같은 자료로 후보 수백 개를 평가하므로 결과를 재사용한다
def _paired_ci(diffs: tuple, confidence: float, resamples: int, seed: int) -> tuple[float, float]:
    rnd, n = random.Random(seed), len(diffs)
    boots = sorted(sum(diffs[rnd.randrange(n)] for _ in range(n)) / n for _ in range(resamples))
    a = (1.0 - confidence) / 2.0
    lo = boots[max(0, int(a * resamples))]
    hi = boots[min(resamples - 1, int((1.0 - a) * resamples) - 1)]
    return lo, hi


def _macro(pairs, min_cases=1):
    """라벨별 (head-base) 평균의 평균(%p). min_cases 미만 라벨은 뺀다. 쓸 수 있는 라벨 수도 돌려 준다."""
    per: dict = {}
    for b, h, cat in pairs:
        if cat:
            per.setdefault(cat, []).append(h - b)
    use = [sum(v) / len(v) for v in per.values() if len(v) >= min_cases]
    return (100.0 * sum(use) / len(use) if use else None), len(use), len(per)


def adjust(metric: str, row: dict, threshold: float, cases_diff, cfg: dict):
    """위반 하나를 다시 본다. None 이면 판단하지 않는다(기존 규칙 그대로 fail). (severity, 설명) 이면 그 심각도로 바꾼다."""
    if not cfg.get("enabled") or metric not in cfg["metrics"]:
        return None
    chg = row.get("change")
    pairs = _pairs(cases_diff)
    if chg is None or len(pairs) < cfg["min_cases"]:
        return None
    if metric == "correctness":
        diffs = [h - b for b, h, _ in pairs]
        if abs(100.0 * sum(diffs) / len(diffs) - chg) > CONSISTENCY_PP:
            return None                       # 케이스별 자료가 요약과 맞지 않는다
        if -chg >= cfg["always_fail_drop_pp"]:
            return "fail", f"하락 {chg:+.1f}%p 가 {cfg['always_fail_drop_pp']:g}%p 이상이라 신뢰구간과 무관하게 fail 유지"
        lo, hi = paired_ci(diffs, cfg["confidence"], cfg["resamples"], cfg["seed"])
        ci = f"{cfg['confidence']*100:g}% 신뢰구간 [{lo*100:+.1f}, {hi*100:+.1f}]%p"
        if hi < 0:
            return "fail", f"하락이 통계적으로 확실함({ci}, 상한 < 0)"
        return "warn", f"하락 {chg:+.1f}%p 이나 {ci} 가 0 을 포함해 우연일 수 있다. 차단하지 않고 사람이 확인(케이스 {len(diffs)}건)"
    if metric == "correctness_macro":
        full, _, n_all = _macro(pairs)
        if full is None or abs(full - chg) > CONSISTENCY_PP:
            return None
        rel, n_rel, _ = _macro(pairs, cfg["min_label_cases"])
        if rel is not None and rel < -threshold:
            return "fail", f"케이스 {cfg['min_label_cases']}건 이상인 라벨 {n_rel}/{n_all}개만 봐도 라벨 평균 {rel:+.1f}%p 로 한도 초과"
        shown = "충분한 라벨 없음" if rel is None else f"충분한 라벨 {n_rel}/{n_all}개만 보면 {rel:+.1f}%p"
        return "warn", f"라벨 평균 {chg:+.1f}%p 이나 건수가 적은 라벨(<{cfg['min_label_cases']}건)이 좌우한 값이다({shown}). 단독 fail 근거로 쓰지 않음"
    return None
