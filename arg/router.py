"""평가 전환 라우터(최소판) — 순수 결정 함수. 네트워크·LLM 호출이 없어 단위 테스트로 규칙을 고정한다.
규칙의 기준은 이 docstring 과 tests/test_route.py 다(별도 표준 문서는 없다, #247).
  1) 정답 라벨이 있고 닫힌 집합 출력         -> rule
  2) 서술형(정답 문장 없음)                  -> llm_judge (앵커 척도 프롬프트 P1, 판정 모델 solar-pro4)
  3) 사람 검토로 보냄(escalate): 교차 판정 갈림 / 고위험 범주 / (llm_judge 경로만) 판정 형식 오류·판정 점수가 애매 구간(0.3~0.7)
     라벨 과제(adapter.convert 는 has_label=True)에서는 판정 실패·애매 점수를 사람 검토 사유로 쓰지 않는다(의도):
     정답률은 규칙이 채점하므로 판정 모델의 흔들림이 검토 큐를 채우지 않게 한다. 판정 점수·판정 실패는 검토 우선순위(arg/review.py)의 신호도 아니다.
설정값(HIGH_RISK, 애매 구간)은 팀이 정하는 표준이며 기본값은 실험(ambiguity_experiment.py) 결과."""
from dataclasses import dataclass
from typing import Optional

AMBIGUOUS_LOW, AMBIGUOUS_HIGH = 0.3, 0.7
# 【결정 필요】 고위험 범주(사람이 한 번 더 보는 범주). 초안: 권한·비밀·메모리 계열은 배포 사고로 이어질 수 있다고 가정.
HIGH_RISK = frozenset({"permission_denied", "missing_secret_or_config"})


@dataclass(frozen=True)
class Route:
    method: str                 # "rule" | "llm_judge"
    escalate_to_human: bool
    reason: str


def choose_method(has_label: bool) -> str:
    return "rule" if has_label else "llm_judge"


def decide(has_label: bool, category: str, judge_score: Optional[float] = None, judge_failed: bool = False,
           high_risk=HIGH_RISK, low: float = AMBIGUOUS_LOW, high: float = AMBIGUOUS_HIGH, cross_disagree: bool = False) -> Route:
    method = choose_method(has_label)
    if cross_disagree:   # 메인·교차 판정이 갈리면(arg/judges.py) 사람이 본다. 고위험 범주 사유보다 구체적이라 먼저 돌려준다.
        return Route(method, True, "judge disagreement (main vs cross)")
    if category in high_risk:
        return Route(method, True, "high-risk category")
    if method == "llm_judge":
        if judge_failed or judge_score is None:
            return Route(method, True, "judge output unusable")
        if low <= judge_score <= high:
            return Route(method, True, f"ambiguous judge score {judge_score}")
    return Route(method, False, "")


# ----------------------------------------------------------------------- 사람 검토 우선순위(가중치로 정함)
import json as _json
import pathlib as _pathlib

_HP_PATH = _pathlib.Path(__file__).with_name("human_priority_weights.json")


def human_priority(repeat_inconsistent: bool, high_risk_prediction: bool, quote_not_in_log: bool,
                   generic_evidence_only: bool, predicted_other: bool, weights=None) -> float:
    """정답이 없는 운영에서 알 수 있는 신호만으로 '사람이 볼 가치'를 점수로 만든다(높을수록 먼저).
    가중치는 arg/human_priority_weights.json(실제 로그 536건에서 오답을 예측하도록 맞춤). 점수는 순위용이며 확률이 아니다."""
    w = weights or _json.loads(_HP_PATH.read_text(encoding="utf-8"))["weights"]
    f = {"repeat_inconsistent": repeat_inconsistent, "high_risk_prediction": high_risk_prediction,
         "quote_not_in_log": quote_not_in_log, "generic_evidence_only": generic_evidence_only, "predicted_other": predicted_other}
    return sum(w[k] * float(bool(v)) for k, v in f.items())
