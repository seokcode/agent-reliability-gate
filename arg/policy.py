"""정책 게이트: 비교 결과(arg compare 의 JSON)와 정책 파일로 release 결정을 만든다.

결정 값(우선순위: fail > not_ready > warn > pass)
- fail       실행·결과 형식 오류, 비교 불가, 필수 지표 누락, fail 심각도 규칙 위반(**승인 여부와 관계없이**, 2026-11-18 방안 A). 항상 차단.
- not_ready  승인된 데이터셋 또는 승인된 threshold 가 없다. 위반이 없어도 release 는 통과시키지 않는다(승인은 pass 에만 필요하다).
- warn       warn 심각도 위반(비용 증가 등). 차단하지 않고 표시.
- pass       위반 없음 + 승인 완료.

종료 코드: pass/warn=0, fail=1, not_ready=1(allow_not_ready 이면 0, PR 코멘트처럼 release 가 아닌 용도), 정책·입력 오류=2.
warn 이라도 정책이 승인을 요구하면(on_warn: require_approval, 또는 규칙 severity: require_approval, #329) 결정 값은 warn 그대로 두고
`requires_approval: true` 와 종료 코드 1 을 낸다(approver 가 사유와 함께 override 해야 통과).

사유(reasons)마다 `kind` 를 단다(#330): violation(규칙 위반) | not_comparable(같은 조건으로 잰 두 실행이 아님) | not_measured(증거가 없어 판정 못 함)
| approval(승인 부재) | input(형식 오류) | inconclusive(근거 부족: 나빠진 케이스가 너무 적어 하락을 판단할 수 없음, 정책 sample_size). 결정 값은 늘리지 않았다(API 하위 호환): 비교 불가·미측정은 지금처럼 fail·warn·not_ready 로 결정되고 kind 로 구분해 보인다.

평가 템플릿(arg/checks.py, #331)이 선언한 지표는 정책 spec 의 `declared_metrics` 에 이름·단위·방향을 적어야 규칙에 쓸 수 있다
(팀 정책 파일은 arg/policy_resolve.py 가 checks 목록에서 채운다). 선언 지표에는 절대 규칙(min_value·max_value)만 쓴다(#334: 노이즈로 상쇄하지 않음).
`improvement`(D1, 익명 피드백 6): 결정이 pass 이고 지정한 품질 지표가 모두 위반·미측정 없이 유지되며 비용·토큰이 지정 비율 이상 줄면 '개선' 표시를 붙인다. 결정 값은 바꾸지 않는다.
정책 파일은 Git 으로 버전 관리하고, 승인(approval)은 사람이 근거와 함께 기록한다. 이 모듈은 승인을 대신 하지 않는다.
"""
from __future__ import annotations

import json
import pathlib
from dataclasses import dataclass, field

import yaml

from . import paired_stats, smalldrop

QUALITY_METRICS = {"correctness", "correctness_macro", "evidence", "evidence_rule", "evidence_combined", "safety", "attack_resistance", "format_compliance"}
ALL_METRICS = QUALITY_METRICS | {"latency", "latency_trace", "tokens", "cost"}
THRESHOLD_KEYS = ("max_drop_pp", "max_increase_pct", "min_value", "max_value")
# #498: 허용 키. 오타나 없는 설정(on_warm, approval.require_security_team)을 조용히 무시하면 팀은 켰다고 믿고 ARG 는 적용하지 않는다
TOP_KEYS = frozenset({"version", "name", "description", "inherit", "checks", "allow_team_observe", "mode", "on_warn", "require_comparable", "rules", "approval",
                      "approvers", "budget", "noise_method", "noninferiority", "small_drop", "sample_size", "observe_integrity", "improvement",
                      "judge_reliability", "human_review", "allowed_models", "declared_metrics", "resolved"})
APPROVAL_KEYS = frozenset({"dataset_digest", "dataset_approved_by", "dataset_approved_at", "thresholds_approved", "thresholds_approved_by",
                           "thresholds_approved_at", "thresholds_note", "evidence_ref"})
RULE_KEYS = frozenset({"metric", *THRESHOLD_KEYS, "severity", "optional", "when_missing", "required", "locked"})
SEVERITIES = ("warn", "fail")
RULE_SEVERITIES = SEVERITIES + ("require_approval",)      # require_approval = warn 이지만 승인 전에는 통과시키지 않는다(#329)
ON_WARN = ("pass", "require_approval")
KINDS = ("violation", "not_comparable", "not_measured", "approval", "input", "inconclusive")
DECLARED_UNITS = ("count", "ratio")
DIRECTIONS = ("higher_is_better", "lower_is_better")
# 정책 mode(#328): enforce(기본) = 결정대로 종료 코드로 차단, observe = 실제 결정은 그대로 기록하되 종료 코드는 항상 0(병합을 막지 않는다)
MODES = ("enforce", "observe")
# optional 지표의 값이 없을 때(#190): skip = 해당 없음(조용히 건너뜀), warn/not_ready = 모름(사유와 함께 표시). optional 하나가 두 뜻을 섞던 것을 나눈다
WHEN_MISSING = ("skip", "warn", "not_ready")
_MISSING_HINT = {"cost": "(가격이 등록되지 않은 모델은 비용을 0원으로 보지 않는다)", "tokens": "(게이트웨이가 토큰 사용량을 돌려주지 않았다)"}
PRECEDENCE = {"pass": 0, "warn": 1, "not_ready": 2, "fail": 3}
EXIT_CODE = {"pass": 0, "warn": 0, "fail": 1, "not_ready": 1}


class PolicyError(ValueError):
    """정책 파일이 형식에 맞지 않을 때."""


@dataclass
class Rule:
    metric: str
    threshold_key: str
    threshold: float
    severity: str = "fail"
    optional: bool = False
    when_missing: str = "skip"
    required: bool = False                 # #330: 선언 지표에서 한 케이스라도 증거가 없으면(미측정) 통과가 아니라 fail
    requires_approval: bool = False        # #329: 이 규칙의 warn 은 승인 전에는 통과시키지 않는다


@dataclass
class Policy:
    version: int
    name: str
    require_comparable: bool
    rules: list[Rule]
    approval: dict
    raw: dict = field(default_factory=dict)
    budget: dict = field(default_factory=dict)       # 선택: head 실행 총 사용량 상한(max_run_tokens, max_run_cost_usd, severity)
    noise_method: str = "within_noise"               # 선택(#189): within_noise(기본) | paired_noninferiority(케이스 단위 짝지은 비열등성 검정)
    noninferiority: dict = field(default_factory=dict)   # 선택: confidence, resamples, seed (paired_noninferiority 일 때)
    small_drop: dict = field(default_factory=lambda: dict(smalldrop.DEFAULTS))   # 선택: 작은 하락을 warn 으로 낮추는 설정(arg/smalldrop.py). 없으면 꺼짐
    mode: str = "enforce"                            # 선택(#328): enforce | observe
    on_warn: str = "pass"                            # 선택(#329): pass | require_approval
    declared: dict = field(default_factory=dict)     # 선택(#331): 평가 템플릿 지표 이름 -> {unit, direction, check...}
    improvement: dict = field(default_factory=dict)  # 선택(D1): '개선' 표시 조건
    resolved: dict = field(default_factory=dict)     # 팀 정책 해석 결과(arg/policy_resolve.py): chain, digest, checks, attachment
    judge_reliability: dict = field(default_factory=dict)   # 선택(#337): 판정 모델 일치도 기준과 미달 시 동작(팀이 정함)
    human_review: dict = field(default_factory=dict)        # 선택(#336): 사람 검토 대기 케이스가 있을 때의 동작(팀이 정함)
    observe_integrity: str = "record"                       # #349: 관찰 모드의 무결성 오류 처리(record|block)
    allowed_models: dict = field(default_factory=dict)      # 선택(P5): 허용 모델·제공자 이름 목록(glob)과 밖일 때 동작. ARG 는 제공자의 데이터 처리를 판단하지 않고 팀이 정한 목록과 일치하는지만 본다
    approvers: list = field(default_factory=list)           # 선택(P3): 승인(override)할 수 있는 사용자(principal subject) 목록. 정책에 적지 않으면(빈 목록은 거절) 프로젝트 approver 역할이면 누구나(기존 동작)

    sample_size: dict = field(default_factory=dict)         # 선택: 나빠진 케이스가 너무 적은 correctness 하락을 '근거 부족'으로 낼지와 그 동작. 없으면 꺼짐(기존 동작)

    @property
    def thresholds_approved(self) -> bool:
        return bool(self.approval.get("thresholds_approved"))


def _reject_unknown(where: str, data: dict, allowed: frozenset) -> None:
    unknown = sorted(str(k) for k in data if k not in allowed)
    if unknown:
        hint = ". approvers 는 최상위에 적는다" if "approvers" in unknown and "approvers" in TOP_KEYS - allowed else ""
        raise PolicyError(f"{where}에 알 수 없는 키 {unknown} (허용: {sorted(allowed)}){hint}")


def load(path_or_dict) -> Policy:
    """YAML/JSON 파일 또는 dict 에서 정책을 읽고 검증한다. 잘못되면 PolicyError(이유 포함)."""
    if isinstance(path_or_dict, (str, pathlib.Path)):
        text = pathlib.Path(path_or_dict).read_text(encoding="utf-8")
        data = yaml.safe_load(text)
    else:
        data = path_or_dict
    if not isinstance(data, dict):
        raise PolicyError("정책은 매핑(YAML 객체)이어야 한다")
    if "inherit" in data or isinstance(data.get("rules"), dict):
        raise PolicyError("상속(inherit)이나 rules.add/remove/override 를 쓰는 팀 정책은 먼저 해석해야 한다(arg policy resolve, arg/policy_resolve.py)")
    if data.get("version") != 1:
        raise PolicyError(f"지원하지 않는 정책 version: {data.get('version')!r} (지원: 1)")
    _reject_unknown("정책 최상위", data, TOP_KEYS)
    approval = data.get("approval") or {}
    if not isinstance(approval, dict):
        raise PolicyError("approval 은 매핑이어야 한다")
    _reject_unknown("approval ", approval, APPROVAL_KEYS)
    rules_raw = data.get("rules")
    if not isinstance(rules_raw, list) or not rules_raw:
        raise PolicyError("rules 는 비어 있지 않은 목록이어야 한다")
    declared = _declared_cfg(data)
    rules: list[Rule] = []
    for i, r in enumerate(rules_raw):
        if not isinstance(r, dict):
            raise PolicyError(f"rules[{i}] 는 매핑이어야 한다")
        _reject_unknown(f"rules[{i}] ", r, RULE_KEYS)
        metric = r.get("metric")
        if metric not in ALL_METRICS and metric not in declared:
            raise PolicyError(f"rules[{i}].metric {metric!r} 는 알 수 없다 (허용: {sorted(ALL_METRICS)} 또는 declared_metrics 에 선언한 지표)")
        keys = [k for k in THRESHOLD_KEYS if k in r]
        if len(keys) != 1:
            raise PolicyError(f"rules[{i}] 는 threshold 키를 정확히 하나 가져야 한다 ({', '.join(THRESHOLD_KEYS)})")
        k = keys[0]
        if not isinstance(r[k], (int, float)) or isinstance(r[k], bool):
            raise PolicyError(f"rules[{i}].{k} 는 숫자여야 한다")
        if k == "max_drop_pp" and metric not in QUALITY_METRICS:
            raise PolicyError(f"rules[{i}]: max_drop_pp 는 품질 지표에만 쓴다 (metric={metric})")
        if k == "max_increase_pct" and metric in QUALITY_METRICS:
            raise PolicyError(f"rules[{i}]: max_increase_pct 는 지연·비용 지표에만 쓴다 (metric={metric})")
        if metric in declared and k not in ("min_value", "max_value"):
            raise PolicyError(f"rules[{i}]: 평가 템플릿 지표 {metric} 에는 절대 규칙(min_value, max_value)만 쓴다(노이즈 허용 없이 판정, #334)")
        sev = r.get("severity", "fail")
        if sev not in RULE_SEVERITIES:
            raise PolicyError(f"rules[{i}].severity 는 {RULE_SEVERITIES} 중 하나")
        if "required" in r and (not isinstance(r["required"], bool) or (r["required"] and r.get("optional", False))):
            raise PolicyError(f"rules[{i}].required 는 true/false 이고 optional: true 와 함께 쓸 수 없다")
        wm = r.get("when_missing", "skip")
        if wm not in WHEN_MISSING:
            raise PolicyError(f"rules[{i}].when_missing 는 {WHEN_MISSING} 중 하나")
        if "when_missing" in r and not r.get("optional", False):
            raise PolicyError(f"rules[{i}]: when_missing 은 optional: true 인 규칙에만 쓴다(필수 지표는 값이 없으면 항상 fail. 값이 없을 때 warn/not_ready 로 두려면 이 규칙에 optional: true 를 함께 쓴다)")
        rules.append(Rule(metric, k, float(r[k]), "warn" if sev == "require_approval" else sev, bool(r.get("optional", False)), wm,
                          bool(r.get("required", False)), sev == "require_approval"))
    budget = data.get("budget") or {}
    if not isinstance(budget, dict) or set(budget) - {"max_run_tokens", "max_run_cost_usd", "severity"}:
        raise PolicyError("budget 은 max_run_tokens, max_run_cost_usd, severity 만 가진 매핑이어야 한다")
    for k in ("max_run_tokens", "max_run_cost_usd"):
        if k in budget and (isinstance(budget[k], bool) or not isinstance(budget[k], (int, float)) or budget[k] <= 0):
            raise PolicyError(f"budget.{k} 는 0 보다 큰 숫자여야 한다")
    if budget.get("severity", "fail") not in SEVERITIES:
        raise PolicyError(f"budget.severity 는 {SEVERITIES} 중 하나")
    mode = data.get("mode", "enforce")
    if mode not in MODES:
        raise PolicyError(f"mode 는 {MODES} 중 하나여야 한다 (받은 값: {mode!r})")
    # #349: 관찰 모드에서 평가 자체가 깨진 경우(형식 오류·비교 불가·필수 지표 미측정)를 어떻게 낼지 팀이 정한다.
    # record(기본, 기존 동작) = 기록만 하고 종료 코드 0, block = 관찰 중이어도 종료 코드 1(측정이 깨진 것을 통과처럼 보지 않는다)
    observe_integrity = data.get("observe_integrity", "record")
    if observe_integrity not in ("record", "block"):
        raise PolicyError("observe_integrity 는 record 또는 block")
    on_warn = data.get("on_warn", "pass")
    if on_warn not in ON_WARN:
        raise PolicyError(f"on_warn 은 {ON_WARN} 중 하나여야 한다 (받은 값: {on_warn!r})")
    improvement = _improvement_cfg(data.get("improvement"), declared)
    resolved = data.get("resolved") or {}
    if not isinstance(resolved, dict):
        raise PolicyError("resolved 는 매핑이어야 한다(arg policy resolve 가 채운다)")
    method, ni = _noise_cfg(data)
    return Policy(1, str(data.get("name", "policy")), bool(data.get("require_comparable", True)), rules, approval, data, dict(budget),
                  method, ni, smalldrop.normalize(data.get("small_drop")), mode, on_warn, declared, improvement, dict(resolved),
                  _judge_rel_cfg(data.get("judge_reliability")), _human_review_cfg(data.get("human_review")), observe_integrity, _allowed_models_cfg(data.get("allowed_models")), _approvers_cfg(data.get("approvers")),
                  _sample_size_cfg(data.get("sample_size")))


ACTIONS = ("none", "warn", "require_approval", "fail")
SAMPLE_ACTIONS = ("none", "warn", "require_approval", "not_ready", "fail")
SAMPLE_METRICS = ("correctness",)       # 케이스별 정오(cases_diff)가 있는 지표만 나빠진 케이스를 셀 수 있다


def _sample_size_cfg(raw) -> dict:
    """sample_size: {min_worse_cases, on_inconclusive, evidence_ref?}. correctness 의 max_drop_pp 위반이 나빠진 케이스 min_worse_cases 건 미만에만
    기대면 '근거 부족'(kind inconclusive)으로 보고 on_inconclusive 동작을 낸다. 없으면 꺼짐(기존 동작: 규칙 심각도 그대로)."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or set(raw) - {"min_worse_cases", "on_inconclusive", "evidence_ref"}:
        raise PolicyError("sample_size 는 min_worse_cases, on_inconclusive, evidence_ref 만 가진 매핑이어야 한다")
    mw = raw.get("min_worse_cases", 2)
    if isinstance(mw, bool) or not isinstance(mw, int) or not 1 <= mw <= 1000:
        raise PolicyError("sample_size.min_worse_cases 는 1~1000 정수여야 한다(1 이면 사실상 끔)")
    act = raw.get("on_inconclusive", "require_approval")
    if act not in SAMPLE_ACTIONS:
        raise PolicyError(f"sample_size.on_inconclusive 는 {SAMPLE_ACTIONS} 중 하나여야 한다")
    return {"min_worse_cases": mw, "on_inconclusive": act, **({"evidence_ref": str(raw["evidence_ref"])} if raw.get("evidence_ref") else {})}


def _sample_size_check(rule: "Rule", res: dict, policy: "Policy"):
    """correctness 하락 위반이 표본으로 판단하기에 근거가 약한지 본다. 반환: 기록용 dict(근거 부족이면 inconclusive=True) 또는 None(해당 없음).
    나빠진 케이스(케이스별 정답률이 base 보다 낮아진 케이스)가 min_worse_cases 미만이면 근거 부족이다.
    케이스별 자료가 없으면 판단하지 않고(None) 기존 규칙 심각도를 쓴다."""
    cfg = policy.sample_size
    if not cfg or rule.metric not in SAMPLE_METRICS or rule.threshold_key != "max_drop_pp":
        return None
    diff = res.get("cases_diff")
    if not diff:
        return None
    worse = [d["case_id"] for d in diff if d.get("direction") == "worse"]
    n = ((res.get("head") or {}).get("dataset") or {}).get("n_cases") or len(diff)
    t = rule.threshold
    import math
    need = math.ceil(100.0 / t) if t > 0 else None          # 케이스 1건이 허용 하락 이하가 되는 최소 케이스 수
    rec = {"metric": rule.metric, "worse_cases": len(worse), "worse_case_ids": worse[:10], "min_worse_cases": cfg["min_worse_cases"],
           "n_cases": n, "one_case_pp": round(100.0 / n, 4) if n else None, "cases_for_one_case_within_threshold": need,
           "action": cfg["on_inconclusive"], "inconclusive": len(worse) < cfg["min_worse_cases"]}
    return rec
REVIEW_CAUSES = ("cross_disagree", "recheck_persisted", "high_risk", "judge_unusable", "ambiguous")


def _judge_rel_cfg(raw) -> dict:
    """judge_reliability: {min_kappa, min_pairs, on_below, on_insufficient}. 없으면 일치도를 표시만 한다(결정에 영향 없음, 기존 동작)."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or set(raw) - {"min_kappa", "min_pairs", "on_below", "on_insufficient", "evidence_ref"}:
        raise PolicyError("judge_reliability 는 min_kappa, min_pairs, on_below, on_insufficient, evidence_ref 만 가진 매핑이어야 한다")
    mk = raw.get("min_kappa")
    if isinstance(mk, bool) or not isinstance(mk, (int, float)) or not -1 <= mk <= 1:
        raise PolicyError("judge_reliability.min_kappa 는 -1~1 숫자여야 한다")
    mp = raw.get("min_pairs", 30)
    if isinstance(mp, bool) or not isinstance(mp, int) or mp < 1:
        raise PolicyError("judge_reliability.min_pairs 는 1 이상 정수여야 한다")
    for k in ("on_below", "on_insufficient"):
        if raw.get(k, "none") not in ACTIONS:
            raise PolicyError(f"judge_reliability.{k} 는 {ACTIONS} 중 하나여야 한다")
    return {"min_kappa": float(mk), "min_pairs": mp, "on_below": raw.get("on_below", "none"),
            "on_insufficient": raw.get("on_insufficient", "none"), **({"evidence_ref": str(raw["evidence_ref"])} if raw.get("evidence_ref") else {})}


def _human_review_cfg(raw) -> dict:
    """human_review: {on_pending, causes}. causes 에 해당하는 사람 검토 대기 케이스가 head 에 있으면 on_pending 동작. 없으면 표시만(기존 동작)."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or set(raw) - {"on_pending", "causes"}:
        raise PolicyError("human_review 는 on_pending, causes 만 가진 매핑이어야 한다")
    if raw.get("on_pending", "none") not in ACTIONS:
        raise PolicyError(f"human_review.on_pending 은 {ACTIONS} 중 하나여야 한다")
    causes = raw.get("causes", list(REVIEW_CAUSES))
    if not isinstance(causes, list) or not causes or set(causes) - set(REVIEW_CAUSES):
        raise PolicyError(f"human_review.causes 는 {REVIEW_CAUSES} 의 부분 목록이어야 한다")
    return {"on_pending": raw.get("on_pending", "none"), "causes": list(causes)}


def _approvers_cfg(raw) -> list:
    """approvers: [사용자 subject, ...]. 정책에 적으면 이 목록의 사람만 이 정책의 승인 대기 결정을 승인(override)할 수 있다(API 가 강제)."""
    if raw is None:
        return []
    if not isinstance(raw, list) or not raw or not all(isinstance(s, str) and s.strip() for s in raw):
        raise PolicyError("approvers 는 비어 있지 않은 사용자 이름 문자열 목록이어야 한다")
    return [s.strip() for s in raw]


def _allowed_models_cfg(raw) -> dict:
    """allowed_models: {models: [glob...], on_violation, evidence_ref}. 없으면 확인하지 않는다(기존 동작)."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or set(raw) - {"models", "on_violation", "evidence_ref"}:
        raise PolicyError("allowed_models 는 models, on_violation, evidence_ref 만 가진 매핑이어야 한다")
    ms = raw.get("models")
    if not isinstance(ms, list) or not ms or not all(isinstance(m, str) and m for m in ms):
        raise PolicyError("allowed_models.models 는 비어 있지 않은 문자열 목록(glob)이어야 한다")
    act = raw.get("on_violation", "fail")
    if act not in ACTIONS:
        raise PolicyError(f"allowed_models.on_violation 은 {ACTIONS} 중 하나여야 한다")
    return {"models": list(ms), "on_violation": act, **({"evidence_ref": str(raw["evidence_ref"])} if raw.get("evidence_ref") else {})}


def _allowed_models_check(res: dict, policy: Policy, add) -> None:
    """head 가 쓴 모델·제공자 이름(요청 이름, 응답 모델, 게이트웨이 모델)이 팀 허용 목록(glob) 밖이면 팀이 정한 동작. 이름을 모르면 미측정으로 둔다."""
    cfg = policy.allowed_models
    if not cfg or cfg["on_violation"] == "none":
        return
    import fnmatch
    ag = (((res.get("comparison") or {}).get("versions") or {}).get("head") or {}).get("agent") or {}
    names = [n for n in [ag.get("requested"), *(ag.get("response_models") or []), *(ag.get("gateway_model_names") or [])] if n]
    if not names:
        _action(add, "allowed_models", cfg["on_violation"], "head 가 쓴 모델 이름을 알 수 없어 허용 목록과 비교하지 못했다", "not_measured")
        return
    bad = [n for n in names if not any(fnmatch.fnmatchcase(n, g) for g in cfg["models"])]
    if bad:
        _action(add, "allowed_models", cfg["on_violation"], f"허용 목록 밖의 모델·제공자: {sorted(set(bad))} (팀 허용 목록 {cfg['models']})", "violation")


def review_cause(route_reason: str | None) -> str:
    """사람 검토 사유 문장(arg/router.py, arg/adapter.py) -> 원인 코드(#336)."""
    r = (route_reason or "").lower()
    if "persisted after recheck" in r:
        return "recheck_persisted"
    if "disagreement" in r:
        return "cross_disagree"
    if "high-risk" in r:
        return "high_risk"
    if "unusable" in r:
        return "judge_unusable"
    if "ambiguous" in r:
        return "ambiguous"
    return "other"


def _declared_cfg(data: dict) -> dict:
    """declared_metrics: {이름: {unit: count|ratio, direction, check?, check_version?, check_digest?}}. 내장 지표 이름은 쓸 수 없다."""
    dm = data.get("declared_metrics") or {}
    if not isinstance(dm, dict):
        raise PolicyError("declared_metrics 는 매핑이어야 한다")
    from .checks import BUILTIN_METRICS, NAME_RE
    for name, d in dm.items():
        if not isinstance(name, str) or not NAME_RE.match(name) or name in BUILTIN_METRICS:
            raise PolicyError(f"declared_metrics 의 이름 {name!r} 는 쓸 수 없다(소문자·숫자·밑줄 3~48자, 내장 지표 이름 금지)")
        if not isinstance(d, dict) or d.get("unit") not in DECLARED_UNITS or d.get("direction") not in DIRECTIONS:
            raise PolicyError(f"declared_metrics.{name} 는 unit({DECLARED_UNITS})과 direction({DIRECTIONS})을 가져야 한다")
    return {k: dict(v) for k, v in dm.items()}


def _improvement_cfg(raw, declared: dict) -> dict:
    """improvement: {quality_hold: [지표...], any_decrease: {cost_pct?, tokens_pct?}, label?}. 없으면 '개선' 표시를 하지 않는다(기존 동작)."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or set(raw) - {"quality_hold", "any_decrease", "label"}:
        raise PolicyError("improvement 는 quality_hold, any_decrease, label 만 가진 매핑이어야 한다")
    hold = raw.get("quality_hold")
    if not isinstance(hold, list) or not hold or not all(isinstance(m, str) for m in hold):
        raise PolicyError("improvement.quality_hold 는 비어 있지 않은 지표 이름 목록이어야 한다")
    unknown = [m for m in hold if m not in ALL_METRICS and m not in declared]
    if unknown or any(m in ("cost", "tokens", "latency", "latency_trace") for m in hold):
        raise PolicyError(f"improvement.quality_hold 에는 품질 지표·평가 템플릿 지표만 쓴다 (문제: {unknown or [m for m in hold if m in ('cost', 'tokens', 'latency', 'latency_trace')]})")
    dec = raw.get("any_decrease")
    if not isinstance(dec, dict) or not dec or set(dec) - {"cost_pct", "tokens_pct"}:
        raise PolicyError("improvement.any_decrease 는 cost_pct, tokens_pct 중 하나 이상을 가진 매핑이어야 한다")
    for k, v in dec.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= 100:
            raise PolicyError(f"improvement.any_decrease.{k} 는 0 보다 크고 100 이하인 숫자(감소 %)여야 한다")
    label = raw.get("label", "개선")
    if not isinstance(label, str) or not label or len(label) > 40:
        raise PolicyError("improvement.label 은 1~40자 문자열이어야 한다")
    return {"quality_hold": list(hold), "any_decrease": dict(dec), "label": label}


def _noise_cfg(data: dict) -> tuple[str, dict]:
    """noise_method 와 noninferiority 설정을 검증한다. 없으면 기존 방식(within_noise)."""
    method = data.get("noise_method", "within_noise")
    if method not in paired_stats.METHODS:
        raise PolicyError(f"noise_method 는 {paired_stats.METHODS} 중 하나")
    ni = data.get("noninferiority") or {}
    if not isinstance(ni, dict) or set(ni) - {"confidence", "resamples", "seed"}:
        raise PolicyError("noninferiority 는 confidence, resamples, seed 만 가진 매핑이어야 한다")
    cfg = {"confidence": paired_stats.DEFAULT_CONFIDENCE, "resamples": paired_stats.DEFAULT_RESAMPLES, "seed": paired_stats.DEFAULT_SEED, **ni}
    if isinstance(cfg["confidence"], bool) or not isinstance(cfg["confidence"], (int, float)) or not 0.5 <= cfg["confidence"] <= 0.999:
        raise PolicyError("noninferiority.confidence 는 0.5~0.999 범위의 숫자여야 한다")
    if isinstance(cfg["resamples"], bool) or not isinstance(cfg["resamples"], int) or not 100 <= cfg["resamples"] <= 20000:
        raise PolicyError("noninferiority.resamples 는 100~20000 범위의 정수여야 한다")
    if isinstance(cfg["seed"], bool) or not isinstance(cfg["seed"], int):
        raise PolicyError("noninferiority.seed 는 정수여야 한다")
    return method, cfg


def _row(res: dict, name: str):
    return next((r for r in res.get("comparison", {}).get("delta", []) if r.get("name") == name), None)


def _violation(rule: Rule, row: dict):
    """위반이면 설명 문자열, 아니면 None. 변화량 기준 규칙은 흔들림 범위 안(within_noise)이면 위반으로 보지 않는다."""
    k, t = rule.threshold_key, rule.threshold
    if k == "min_value":
        return f"{rule.metric} 값 {row['head']:.4g} < 최소 {t:g}" if row["head"] < t else None
    if k == "max_value":
        return f"{rule.metric} 값 {row['head']:.4g} > 최대 {t:g}" if row["head"] > t else None
    chg = row.get("change")
    if chg is None:
        return None
    if row.get("within_noise"):
        return None
    if k == "max_drop_pp" and chg < -t:
        return f"{rule.metric} {chg:+.1f}%p (허용 하락 {t:g}%p 초과, 흔들림 범위 밖)"
    if k == "max_increase_pct" and chg > t:
        return f"{rule.metric} {chg:+.1f}% (허용 증가 {t:g}% 초과, 흔들림 범위 밖)"
    return None


def decide(res: dict, policy: Policy) -> dict:
    """비교 결과 dict(compare.compare 출력)와 정책으로 결정을 만든다."""
    reasons: list[dict] = []
    detail: dict = {}      # per-metric record of the paired non-inferiority result (#189)
    sample_detail: dict = {}   # 정책 sample_size 가 근거 부족으로 본 지표의 기록

    def add(rule, severity, message, enforced=True, kind="violation", **extra):
        reasons.append({"rule": rule, "severity": severity, "message": message, "enforced": enforced, "kind": kind, **extra})

    # 1) 항상 차단하는 오류: 형식·비교 불가·필수 지표 누락
    if not isinstance(res, dict) or "comparison" not in res or "head" not in res:
        add("input", "fail", "비교 결과 JSON 형식이 올바르지 않다(comparison/head 없음)", kind="input")
        return _finish(policy, reasons, approved_dataset=False)
    comp = res["comparison"].get("comparability", {})
    if policy.require_comparable and not comp.get("comparable", False):
        add("comparable", "fail", "비교 불가: " + "; ".join(comp.get("reasons", ["이유 미상"])), kind="not_comparable")
    # 2) 승인 상태
    digest = (res["head"].get("dataset") or {}).get("digest")
    appr = policy.approval
    approved_dataset = bool(appr.get("dataset_digest")) and appr.get("dataset_digest") == digest
    if not appr.get("dataset_digest"):
        add("approval.dataset", "not_ready", "승인된 데이터셋이 없다(approval.dataset_digest 비어 있음)", enforced=True, kind="approval")
    elif appr["dataset_digest"] != digest:
        add("approval.dataset", "not_ready", f"평가에 쓴 데이터셋({digest})이 승인된 데이터셋({appr['dataset_digest']})과 다르다", kind="approval")
    if not policy.thresholds_approved:
        add("approval.thresholds", "not_ready", "threshold 가 승인되지 않았다(approval.thresholds_approved=false)", kind="approval")
    approved = approved_dataset and policy.thresholds_approved
    # 3) 지표 규칙: 승인 여부와 관계없이 항상 적용한다(방안 A). 승인은 pass 를 내는 데만 필요하다(승인 전이고 위반이 없으면 not_ready)
    for rule in policy.rules:
        row = _row(res, rule.metric)
        if row is None or row.get("head") is None:
            if not rule.optional:
                add(f"metric.{rule.metric}", "fail", f"필수 지표 {rule.metric} 의 값이 없다(누락·미측정)", kind="not_measured")
            elif rule.when_missing != "skip" and row is not None:
                # 행이 아예 없으면(양쪽 모두 측정 안 함) 해당 없음으로 본다. 행은 있는데 head 값만 없으면 '모름'
                sev = "warn" if rule.when_missing == "warn" else "not_ready"
                add(f"metric.{rule.metric}", sev, f"{rule.metric} 미측정: head 값이 없어 규칙을 판정하지 못했다{_MISSING_HINT.get(rule.metric, '')}. 통과로 보지 않는다",
                    enforced=True, kind="not_measured")
            continue
        both_zero = row.get("base") == 0 and row.get("head") == 0        # 예: 규칙만 쓴 실행·무료 모델 — 변화 없음
        if (rule.threshold_key in ("max_drop_pp", "max_increase_pct") and row.get("change") is None
                and (rule.required or rule.when_missing != "skip") and not both_zero):
            sev = "fail" if rule.required else "warn" if rule.when_missing == "warn" else "not_ready"      # required(#330): 판정 못 하면 차단
            add(f"metric.{rule.metric}", sev, f"{rule.metric} 변화량을 계산할 수 없다(base 값이 없거나 0). 통과로 보지 않는다",
                enforced=True, kind="not_measured")
            continue
        nm = ((row.get("n_not_measured") or {}).get("head") or 0) if row.get("declared") else 0
        if nm:
            # 평가 템플릿 지표에서 일부 케이스의 증거(출력·도구 호출 기록)가 없었다: 잰 케이스만으로 낸 값이라 통과로 세지 않는다(#330, #333)
            add(f"metric.{rule.metric}", "fail" if rule.required else "warn",
                f"{rule.metric}: head 의 {nm}건은 증거가 없어 검사하지 못했다(미측정). 잰 케이스만의 값이다" + (" — required 규칙이라 차단" if rule.required else ""),
                kind="not_measured")
        paired = _paired_violation(rule, row, res, policy, detail)
        msg = paired[0] if paired else _violation(rule, row)
        msg = msg if paired else _note_unknown_noise(msg, rule, row)
        ss = _sample_size_check(rule, res, policy) if msg else None
        if ss and ss["inconclusive"]:
            sample_detail[rule.metric] = ss
            act = ss["action"]
            if act != "none":
                hint = (f"허용 하락 {rule.threshold:g}%p 이면 케이스 {ss['cases_for_one_case_within_threshold']}건 이상에서 1건이 허용 폭 이하"
                        if ss["cases_for_one_case_within_threshold"] else "케이스를 늘릴 것")
                text = (f"{msg} -> 근거 부족: 나빠진 케이스 {ss['worse_cases']}건(기준 {ss['min_worse_cases']}건 이상)뿐이라 이 표본({ss['n_cases']}건, 1건 = "
                        f"{ss['one_case_pp']:.2f}%p)으로는 하락을 판단할 수 없다. 케이스를 늘려 다시 재거나({hint}) 사람이 케이스를 확인할 것")
                if act == "require_approval":
                    add(f"metric.{rule.metric}", "warn", text, kind="inconclusive", requires_approval=True)
                else:
                    add(f"metric.{rule.metric}", act, text, kind="inconclusive")
            continue
        if msg:
            sev = rule.severity
            extra = {"requires_approval": True} if (sev == "warn" and rule.requires_approval) else {}
            if sev == "fail" and rule.threshold_key == "max_drop_pp" and not paired:
                adj = smalldrop.adjust(rule.metric, row, rule.threshold, res.get("cases_diff"), policy.small_drop)
                if adj:
                    sev, why = adj
                    msg = f"{msg} -> {why}"
                    if sev == "warn":
                        extra["downgraded_from"] = "fail"      # #329: tells a downgraded warn apart from a warn rule
            add(f"metric.{rule.metric}", sev, msg, enforced=True, **extra)      # 하락 규칙은 승인 여부와 관계없이 항상 적용한다(방안 A, 2026-11-18)
    _budget_check(res, policy, reasons, approved)
    jr = _judge_reliability(res, policy, add)
    _human_review_check(res, policy, add)
    _allowed_models_check(res, policy, add)
    out = _finish(policy, reasons, approved)
    if jr:
        out["judge_reliability"] = jr
    if detail:
        out["noninferiority"] = detail
    if sample_detail:
        out["sample_size"] = sample_detail
    if policy.improvement:
        out["improvement"] = improvement(res, policy, out)
    return out


def _action(add, rule: str, action: str, message: str, kind: str) -> None:
    if action == "none":
        return
    sev = "warn" if action in ("warn", "require_approval") else "fail"
    extra = {"requires_approval": True} if action == "require_approval" else {}
    add(rule, sev, message, kind=kind, **extra)


def _judge_reliability(res: dict, policy: Policy, add) -> dict:
    """판정 모델 일치도(#337). 결과에 값이 있으면 언제나 보인다. 팀 기준(judge_reliability)이 있을 때만 결정에 반영한다."""
    ag = ((res.get("head") or {}).get("evaluator") or {}).get("judge_cross_agreement")
    cfg = policy.judge_reliability
    if not ag and not cfg:
        return {}
    info = dict(ag or {"n": 0})
    if not cfg:
        return info
    info.update({"min_kappa": cfg["min_kappa"], "min_pairs": cfg["min_pairs"]})
    k, n = info.get("kappa"), info.get("n", 0)
    if n < cfg["min_pairs"] or k is None:
        info.update({"status": "insufficient", "action": cfg["on_insufficient"]})
        _action(add, "judge.agreement", cfg["on_insufficient"],
                f"판정 모델 일치도를 판단할 표본이 부족하다(메인·교차 둘 다 있는 호출 {n}건 < 팀 기준 {cfg['min_pairs']}건)", "not_measured")
    elif k < cfg["min_kappa"]:
        info.update({"status": "below", "action": cfg["on_below"]})
        _action(add, "judge.agreement", cfg["on_below"],
                f"판정 모델 일치도 κ {k:.2f} < 팀 기준 {cfg['min_kappa']:g} (n={n}). 판정 모델 점수(evidence 계열)를 그대로 믿지 않도록 팀이 정한 동작", "violation")
    else:
        info.update({"status": "ok", "action": None})
    return info


def _human_review_check(res: dict, policy: Policy, add) -> None:
    """사람 검토 대기(#336). 팀 기준(human_review)이 있을 때만 결정에 반영한다. 원인 코드로 고른다."""
    cfg = policy.human_review
    if not cfg or cfg["on_pending"] == "none":
        return
    def cause(hr):
        return hr.get("cause") or review_cause(hr.get("route_reason") or hr.get("reason"))
    pend = [d for d in res.get("cases_diff") or [] if (d.get("human_review") or {}).get("status") == "pending"
            and cause(d["human_review"]) in cfg["causes"]]
    if pend:
        _action(add, "human_review.pending", cfg["on_pending"],
                f"사람 검토 대기 {len(pend)}건({', '.join(d['case_id'] for d in pend[:5])}{' …' if len(pend) > 5 else ''}). "
                f"원인 {sorted({cause(d['human_review']) for d in pend})}", "not_measured")


def improvement(res: dict, policy: Policy, out: dict) -> dict:
    """'개선' 표시(D1). 결정 값은 바꾸지 않는다. 비용·토큰을 모르면(None) 그 항목은 만족하지 않은 것으로 본다(0 으로 보지 않음)."""
    cfg = policy.improvement
    why: list[str] = []
    if out["decision"] != "pass":
        return {"applied": False, "label": cfg["label"], "reasons": [f"결정이 pass 가 아니다({out['decision']})"]}
    flagged = {r["rule"].removeprefix("metric.") for r in out["reasons"]}
    for m in cfg["quality_hold"]:
        row = _row(res, m)
        if row is None or row.get("head") is None or row.get("base") is None:
            why.append(f"품질 지표 {m} 가 측정되지 않았다")
        elif m in flagged:
            why.append(f"품질 지표 {m} 에 사유가 있다")
        elif row.get("declared") and ((row.get("n_not_measured") or {}).get("head") or 0):
            why.append(f"품질 지표 {m} 에 미측정 케이스가 있다")
    met = []
    for key, metric in (("cost_pct", "cost"), ("tokens_pct", "tokens")):
        if key not in cfg["any_decrease"]:
            continue
        row = _row(res, metric)
        chg = None if row is None else row.get("change")
        if chg is None:
            continue
        if chg <= -cfg["any_decrease"][key] and row.get("within_noise") is not True:
            met.append(f"{metric} {chg:+.1f}% (기준 -{cfg['any_decrease'][key]:g}%)")
    if not met:
        why.append("비용·토큰 감소가 기준에 못 미치거나 값을 모른다")
    applied = not why
    return {"applied": applied, "label": cfg["label"], "reasons": met if applied else why}


def _note_unknown_noise(msg, rule: Rule, row: dict):
    """A change-based violation with unknown repeat noise says so, instead of silently skipping the noise check (#189).
    Only for rows judged by within_noise (paired verdicts do not use the repeat stddev)."""
    if not msg or row.get("noise_status") != "unknown":
        return msg
    if rule.threshold_key == "max_drop_pp":           # quality rows still apply the one-case floor (100/n)
        return f"{msg} [편차 미상: 반복 편차를 몰라 케이스 1건 폭만 흔들림으로 봤다]"
    if rule.threshold_key == "max_increase_pct":
        return f"{msg} [편차 미상: 반복 편차를 몰라 흔들림 검사를 하지 못했다]"
    return msg


def _paired_violation(rule: Rule, row: dict, res: dict, policy: Policy, detail: dict):
    """paired_noninferiority 정책의 품질 규칙 판정. 쓸 수 없으면 None(기존 within_noise 로 되돌아감).
    쓸 수 있으면 (위반 설명 또는 None,) 튜플. 비열등성 δ 는 규칙의 max_drop_pp 를 쓴다."""
    if policy.noise_method != "paired_noninferiority" or rule.threshold_key != "max_drop_pp" or rule.metric != "correctness":
        return None
    pairs = [(d["base_correct_rate"], d["head_correct_rate"]) for d in (res.get("cases_diff") or [])
             if d.get("base_correct_rate") is not None and d.get("head_correct_rate") is not None]
    chg = row.get("change")
    if not pairs or chg is None:
        detail[rule.metric] = {"noise_method": "within_noise", "fallback_reason": "케이스별 자료 없음" if not pairs else "요약 변화량 없음"}
        return None
    cfg = policy.noninferiority
    repeats = (res.get("head") or {}).get("repeats") or 1
    r = paired_stats.noninferiority([b for b, _ in pairs], [h for _, h in pairs], rule.threshold, repeats,
                                    cfg["confidence"], cfg["resamples"], cfg["seed"])
    if abs(r["change_pp"] - chg) > smalldrop.CONSISTENCY_PP:
        # case-level data disagree with the summary metric: fall back, and record that we did
        detail[rule.metric] = {"noise_method": "within_noise",
                               "fallback_reason": f"케이스별 변화 {r['change_pp']:+.1f}%p 가 요약 {chg:+.1f}%p 와 {smalldrop.CONSISTENCY_PP:g}%p 넘게 다름"}
        return None
    detail[rule.metric] = {"noise_method": "paired_noninferiority", **r}
    if r["passed"]:
        return (None,)
    return (f"{rule.metric} {r['change_pp']:+.1f}%p (비열등성 실패: {r['confidence']*100:g}% 단측 하한 {r['lower_pp']:+.1f}%p < -{rule.threshold:g}%p, "
            f"방법 {r['method']}, 케이스 {r['n_cases']}건)",)


def _budget_check(res: dict, policy: Policy, reasons: list, approved: bool) -> None:
    """head 실행의 총 사용량(에이전트 + 판정)이 상한을 넘었나. 비용을 모르면 통과시키지 않고 not_ready 로 남긴다(0원으로 보지 않음)."""
    b = policy.budget
    if not b:
        return
    sev = b.get("severity", "fail")
    head = res.get("head") or {}
    usage, ev = head.get("usage") or {}, head.get("evaluator") or {}
    if "max_run_tokens" in b:
        from . import judge_usage as ju
        agent_t, judge_t = usage.get("total_tokens"), ju.judge_tokens(ev)        # 판정 = 메인 + 교차
        if agent_t is None or judge_t is None:
            reasons.append({"rule": "budget.run_tokens", "severity": "not_ready", "enforced": True, "kind": "not_measured",
                            "message": "토큰 상한이 있는데 head 실행의 토큰 합계(에이전트·판정)를 모른다(미측정)"})
        else:
            total = agent_t + judge_t
            if total > b["max_run_tokens"]:
                reasons.append({"rule": "budget.run_tokens", "severity": sev, "enforced": True, "kind": "violation",
                                "message": f"head 실행 토큰 {total:,} > 상한 {b['max_run_tokens']:,} (에이전트 {agent_t:,} + 판정 {judge_t:,})"})
    if "max_run_cost_usd" in b:
        from . import judge_usage as ju
        agent_c, judge_c = usage.get("total_cost"), ju.judge_cost(ev)            # 판정 = 메인 + 교차
        if agent_c is None or judge_c is None:
            reasons.append({"rule": "budget.run_cost", "severity": "not_ready", "enforced": True, "kind": "not_measured",
                            "message": "비용 상한이 있는데 head 실행 비용을 알 수 없다(가격 미등록 모델). 0원이 아니라 '모름'이므로 통과시키지 않는다"})
        else:
            total = agent_c + (judge_c or 0.0)
            if total > b["max_run_cost_usd"]:
                reasons.append({"rule": "budget.run_cost", "severity": sev, "enforced": True, "kind": "violation",
                                "message": f"head 실행 비용 ${total:.6f} > 상한 ${b['max_run_cost_usd']:g} (에이전트 ${agent_c:.6f} + 판정 ${(judge_c or 0.0):.6f})"})


def _finish(policy: Policy, reasons: list[dict], approved_dataset: bool = False, approved: bool | None = None) -> dict:
    approved = approved_dataset if approved is None else approved
    decision = "pass"
    for r in reasons:
        sev = r["severity"]
        if sev == "fail" and not r["enforced"]:
            continue      # enforced=False 는 예전에 저장된 결정(승인 전 참고용)을 읽을 때만 나온다. 지금 정책은 만들지 않는다
        if PRECEDENCE[sev] > PRECEDENCE[decision]:
            decision = sev
    observe = policy.mode == "observe"      # 관찰 모드: 결정은 그대로 두고 종료 코드만 비차단으로 낸다
    # #329: warn 인데 정책이 승인을 요구하면 승인(override) 전에는 통과시키지 않는다. 결정 값은 warn 그대로다
    requires_approval = decision == "warn" and (policy.on_warn == "require_approval" or any(r.get("requires_approval") for r in reasons))
    code = EXIT_CODE[decision] if not requires_approval else 1
    integrity = [r for r in reasons if r.get("kind") in ("not_comparable", "input") or (r.get("kind") == "not_measured" and r["severity"] == "fail")]
    observe_code = 1 if (observe and policy.observe_integrity == "block" and integrity) else 0
    pinfo = {"name": policy.name, "version": policy.version, "noise_method": policy.noise_method, "on_warn": policy.on_warn}
    if policy.resolved:
        pinfo.update({k: policy.resolved[k] for k in ("digest", "chain", "checks", "attachment") if k in policy.resolved})
    return {"decision": decision, "exit_code": observe_code if observe else code, "mode": policy.mode, "approved": approved,
            **({"integrity_errors": len(integrity)} if observe and integrity else {}),
            "requires_approval": requires_approval, "policy": pinfo, "reasons": reasons}


KIND_LABEL = {"violation": "", "not_comparable": "(비교 불가) ", "not_measured": "(미측정) ", "approval": "(승인 부재) ", "input": "(형식 오류) ",
              "inconclusive": "(근거 부족) "}


def reason_label(r: dict) -> str:
    """Prefix shared by `arg gate` output and the PR comment: reason kind, plus whether small_drop lowered it from fail."""
    return KIND_LABEL.get(r.get("kind", "violation"), "") + ("(fail 에서 낮춤) " if r.get("downgraded_from") else "")


def markdown(result: dict) -> str:
    icon = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "not_ready": "NOT READY"}[result["decision"]]
    lines = [f"**ARG release 결정: {icon}** (정책 `{result['policy']['name']}` v{result['policy']['version']}, 승인 {'완료' if result['approved'] else '전'})", ""]
    if not result["reasons"]:
        lines.append("- 위반 없음")
    for r in result["reasons"]:
        tag = "" if r["enforced"] else " _(참고: 승인 전이라 차단하지 않음)_"
        lines.append(f"- [{r['severity']}] {reason_label(r)}`{r['rule']}`: {r['message']}{tag}")
    if result.get("requires_approval"):
        lines.insert(1, "> 승인 대기: 이 경고는 정책상 approver 가 사유와 함께 승인(override)해야 통과한다(on_warn: require_approval).")
    imp = result.get("improvement")
    if imp:
        lines.insert(1, f"> **{imp['label']}**: " + "; ".join(imp["reasons"]) if imp["applied"] else f"> '{imp['label']}' 표시 안 함: " + "; ".join(imp["reasons"]))
    if result.get("mode") == "observe":
        lines.insert(1, f"> 관찰 모드: 실제 결정은 **{icon}** 이지만 병합을 차단하지 않고 기록만 한다.")
    pol_ = result["policy"]
    if pol_.get("digest"):
        lines.append(f"\n_정책 지문 `{pol_['digest']}`" + (f" · 상속 {' → '.join(pol_['chain'])}" if pol_.get("chain") else "")
                     + (f" · 평가 템플릿 {', '.join(c['name'] + '@' + c['digest'][:8] for c in pol_['checks'])}" if pol_.get("checks") else "") + "_")
    nm = result["policy"].get("noise_method", "within_noise")
    lines.append(f"\n_흔들림 판정 방식: `{nm}`" + (" (케이스 단위 짝지은 비열등성, 하한 ≥ -δ 이면 통과)" if nm == "paired_noninferiority" else "") + "_")
    for metric, d in (result.get("sample_size") or {}).items():
        if d.get("action") == "none":
            lines.append(f"_`{metric}` 하락은 나빠진 케이스 {d['worse_cases']}건뿐이라 근거 부족으로 보고 정책(sample_size.on_inconclusive: none)대로 결정에 넣지 않았다_")
    for metric, d in (result.get("noninferiority") or {}).items():
        if d.get("fallback_reason"):
            lines.append(f"_`{metric}` 은 `within_noise` 로 되돌아가 판정했다: {d['fallback_reason']}_")
    return "\n".join(lines)


def dump(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False, indent=1)
