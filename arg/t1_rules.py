"""결정적 1차 규칙(T1, 모델 호출 없음) — 로그만 보고 라벨을 확정할 수 있는 경우를 모델 호출 없이 처리한다.

지금은 규칙이 하나다.
  unspecified: 로그가 래퍼 줄(`##[error]Process completed with exit code 1.`, `Task failed`, npm ELIFECYCLE 등)만 있고
               그 앞뒤에 원인으로 읽히는 줄이 하나도 없으면 라벨은 `unspecified_failure` 이다
               (판단 근거는 arg/datasets/unspecified.py 의 보수적 탐지기).

**정답 판정(gold)과 헷갈리지 마라.** 이 규칙은 두 곳에서 서로 다르게 쓴다.
  (a) 운영 분류: `arg run --t1-rules unspecified` 처럼 **명시적으로 켰을 때만** 해당 케이스의 모델 호출을 생략한다(비용·지연 0, label_source=rule).
      평가(정답 라벨이 있는 실행)에서는 기본으로 꺼 둔다. 켜면 정확도가 '모델'이 아니라 '규칙'의 점수를 섞어 모델 비교가 오염되기 때문이다.
  (b) 평가용 정답 제안: `arg datasets suggest` 가 사람 감사 대상에 `suggested_label` 을 자동으로 채워 준다(사람은 확인만 한다).
      이 값은 정답이 아니라 '제안'이며 사람이 확인한 뒤에만 정답이 된다.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .datasets import unspecified as _u

UNSPECIFIED = "unspecified"
KNOWN_RULES = (UNSPECIFIED,)
LABEL_UNSPECIFIED = _u.LABEL


@dataclass(frozen=True)
class RuleHit:
    rule: str
    label: str
    evidence: str   # 사람이 읽는 근거(래퍼 줄 요약)


def parse(spec) -> tuple[str, ...]:
    """`--t1-rules` 값(쉼표 구분 문자열 / 리스트 / None / 'none')을 규칙 이름 튜플로. 모르는 이름은 오류."""
    if spec is None:
        return ()
    items = [s.strip() for s in (spec.split(",") if isinstance(spec, str) else spec) if str(s).strip()]
    if not items or [i.lower() for i in items] == ["none"]:
        return ()
    bad = [i for i in items if i not in KNOWN_RULES]
    if bad:
        raise ValueError(f"알 수 없는 T1 규칙 {bad} (사용 가능: {', '.join(KNOWN_RULES)})")
    return tuple(dict.fromkeys(items))


def apply(log: str, rules: tuple[str, ...]) -> Optional[RuleHit]:
    """로그가 켜진 규칙에 걸리면 RuleHit, 아니면 None. 원인 줄이 하나라도 있으면 걸리지 않는다."""
    if UNSPECIFIED in rules:
        v = _u.classify_strict(log)     # 자동 확정에는 엄격판만: 래퍼 전용이고 실패한 단계의 출력이 하나도 없을 때
        if v.wrapper_only:
            shown = "; ".join(v.wrapper_lines[:3])
            return RuleHit(UNSPECIFIED, LABEL_UNSPECIFIED, f"래퍼 줄만 있고 실패한 단계의 출력이 없다: {shown}")
    return None


def suggest(log: str) -> dict:
    """사람 감사 도구용 자동 제안(정답이 아니다). 두 단계:
      strict: 래퍼 전용 + 실패한 단계의 출력 없음. 5모델 합의와 모순된 사례가 없었다(T1 자동 확정에도 이 단계만 쓴다).
      weak  : 래퍼 전용이지만 단계 출력(도움말·표·경고·진행 줄 등)이 있다. 원인 키워드가 없을 뿐 원인일 수 있어 합의와 자주 어긋난다.
              (이 단계는 힌트로만 보여 주고 라벨을 채우지 않는다.)
    """
    hit = apply(log, KNOWN_RULES)
    if hit:
        return {"suggested_label": hit.label, "tier": "strict", "rule": hit.rule, "reason": hit.evidence}
    if _u.is_unspecified_candidate(log):
        shown = "; ".join(_u.last_step_output(log)[:2])
        return {"suggested_label": "", "tier": "weak", "rule": UNSPECIFIED,
                "reason": f"래퍼 줄만 있고 원인 키워드는 없지만 단계 출력이 있다(원인일 수 있음): {shown}"}
    return {"suggested_label": "", "tier": "", "rule": "", "reason": ""}


def suggest_label(log: str) -> str:
    """strict 제안의 라벨(없으면 빈 문자열)."""
    return suggest(log)["suggested_label"]


def rule_call(case_id: str, rep: int, hit: RuleHit) -> dict:
    """모델 호출 대신 쓰는 '호출 결과'. 토큰·비용·지연은 0(규칙은 공짜이고 즉시 끝난다), 출력 첫 줄이 라벨이라 형식도 지킨 것으로 본다."""
    return {"text": f"{hit.label}\n{hit.evidence}", "prompt_tokens": 0, "completion_tokens": 0, "cost_header": 0.0,
            "finish_reason": "rule", "latency_ms": 0.0, "litellm_call_id": None,
            "case_id": case_id, "rep": rep, "label": hit.label, "label_mode": "first_line",
            "evidence_text": hit.evidence, "gen_name": f"rule-{case_id}-r{rep}", "case_latency_ms": 0.0,
            "label_source": "rule", "t1_rule": hit.rule}
