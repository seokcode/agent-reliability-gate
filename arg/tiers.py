"""단계 판정(계획서 5.2, 안건 2): R(규칙) -> M(메인) -> X(교차) -> H(사람). 순수 함수라 모델 호출이 없다.

케이스 단위(단답형)와 노드 단위(결정 트리)에 같은 함수를 쓴다: 호출하는 쪽이 `unit_id`(케이스 id 또는 `케이스:노드`)만 다르게 준다.

M -> X 로 넘기는 조건(설정으로 켜고 끈다. 기본은 아래 전부 켬 — 넓힌 조건의 교차 호출 비율은 측정 전이다, 5.2 마지막 항):
  high_risk(고위험 라벨) · low_evidence(근거 점수 0.20 미만) · format_error · ambiguous_label(other, unspecified_failure) ·
  close_flag(메인이 '가깝다'고 표시) · jev_low(jev 확률이 기준 미만)
X -> H: 메인과 교차가 갈릴 때만 사람 후보가 된다(실제로 묻는지는 `arg.human_queue` 가 영향 기준으로 고른다).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .router import HIGH_RISK

AMBIGUOUS_LABELS = frozenset({"other", "unspecified_failure"})
LOW_EVIDENCE = 0.20
ALL_CONDITIONS = ("high_risk", "low_evidence", "format_error", "ambiguous_label", "close_flag", "jev_low")


@dataclass
class TierConfig:
    conditions: tuple[str, ...] = ALL_CONDITIONS
    high_risk: frozenset = HIGH_RISK
    ambiguous: frozenset = AMBIGUOUS_LABELS
    low_evidence: float = LOW_EVIDENCE
    jev_min_prob: float | None = None          # None 이면 jev 조건은 쓰지 않는다(jev 기본 꺼짐)

    def __post_init__(self):
        bad = [c for c in self.conditions if c not in ALL_CONDITIONS]
        if bad:
            raise ValueError(f"알 수 없는 교차 조건: {bad}")


@dataclass
class TierResult:
    unit_id: str
    made_by: str                       # R | M | X
    label: str | None
    status: str                        # exact | close | disputed | pending
    reached: list[str] = field(default_factory=list)      # 거친 단계 순서, 예: ["R", "M", "X"]
    cross_reasons: list[str] = field(default_factory=list)
    human_candidate: bool = False
    main_label: str | None = None
    cross_label: str | None = None
    same_provider: bool = False


def cross_reasons(main: dict, cfg: TierConfig) -> list[str]:
    """메인 결과에서 교차로 넘길 사유. main: {label, evidence_score?, format_error?, close?, jev_prob?}."""
    out: list[str] = []
    on = set(cfg.conditions)
    label = main.get("label")
    if "high_risk" in on and label in cfg.high_risk:
        out.append("high_risk")
    ev = main.get("evidence_score")
    if "low_evidence" in on and ev is not None and ev < cfg.low_evidence:
        out.append("low_evidence")
    if "format_error" in on and main.get("format_error"):
        out.append("format_error")
    if "ambiguous_label" in on and label in cfg.ambiguous:
        out.append("ambiguous_label")
    if "close_flag" in on and main.get("close"):
        out.append("close_flag")
    jp = main.get("jev_prob")
    if "jev_low" in on and cfg.jev_min_prob is not None and jp is not None and jp < cfg.jev_min_prob:
        out.append("jev_low")
    return out


def decide(unit_id: str, rule: str | None = None, main: dict | None = None, cross: dict | None = None,
           cfg: TierConfig | None = None, tree=None, same_provider: bool = False) -> TierResult:
    """한 단위의 단계 판정.
    rule: 규칙이 정한 라벨(없으면 None). main/cross: {label, ...}. 교차는 호출하는 쪽이 사유가 있을 때만 채워서 준다(없으면 교차 안 함).
    교차가 필요한데 아직 결과가 없으면 status 'pending' 과 cross_reasons 를 돌려 호출하는 쪽이 교차를 부르게 한다."""
    from .refanswer import derive_status
    cfg = cfg or TierConfig()
    if rule is not None:
        return TierResult(unit_id, "R", rule, "exact", ["R"])
    if main is None:
        return TierResult(unit_id, "M", None, "pending", ["R"], [], False)
    reasons = cross_reasons(main, cfg)
    reached = ["R", "M"]
    if not reasons:
        return TierResult(unit_id, "M", main.get("label"), derive_status(main.get("label"), None, tree), reached, [], False, main.get("label"))
    if cross is None:
        return TierResult(unit_id, "M", main.get("label"), "pending", reached, reasons, False, main.get("label"))
    reached.append("X")
    st = derive_status(main.get("label"), cross.get("label"), tree, close_flag=bool(main.get("close")))
    # 교차 결과가 갈린 경우 최종 라벨은 메인 라벨로 두고(기준 답은 사람이 정할 때까지 잠정), 사람 후보로 표시한다
    return TierResult(unit_id, "X", main.get("label"), st, reached, reasons, st == "disputed", main.get("label"), cross.get("label"), same_provider)


def cross_call_rate(results: list[TierResult]) -> dict:
    """측정용: 조건별 교차 호출 비율과 갈림 비율(5.2 마지막 항, 2-6)."""
    n = len(results)
    crossed = [r for r in results if "X" in r.reached or r.cross_reasons]
    from collections import Counter
    by = Counter(c for r in crossed for c in r.cross_reasons)
    done = [r for r in results if "X" in r.reached]
    return {"units": n, "cross_needed": len(crossed), "cross_rate": (len(crossed) / n) if n else None, "by_condition": dict(by),
            "cross_done": len(done), "disagree": sum(1 for r in done if r.status == "disputed"),
            "disagree_rate": (sum(1 for r in done if r.status == "disputed") / len(done)) if done else None}
