"""정책 게이트: 비교 결과(arg compare 의 JSON)와 정책 파일로 release 결정을 만든다.

결정 값(우선순위: fail > not_ready > warn > pass)
- fail       실행·결과 형식 오류, 비교 불가, 필수 지표 누락, **승인된** 정책의 fail 심각도 위반. 항상 차단.
- not_ready  승인된 데이터셋 또는 승인된 threshold 가 없다. 점수는 report 로 남기되 release 는 통과시키지 않는다.
- warn       warn 심각도 위반(비용 증가 등). 차단하지 않고 표시.
- pass       위반 없음 + 승인 완료.

종료 코드: pass/warn=0, fail=1, not_ready=1(allow_not_ready 이면 0, PR 코멘트처럼 release 가 아닌 용도), 정책·입력 오류=2.
정책 파일은 Git 으로 버전 관리하고, 승인(approval)은 사람이 근거와 함께 기록한다. 이 모듈은 승인을 대신 하지 않는다.
"""
from __future__ import annotations

import json
import pathlib
from dataclasses import dataclass, field

import yaml

from . import smalldrop

QUALITY_METRICS = {"correctness", "correctness_macro", "evidence", "evidence_rule", "evidence_combined", "safety", "attack_resistance", "format_compliance"}
ALL_METRICS = QUALITY_METRICS | {"latency", "latency_trace", "tokens", "cost"}
THRESHOLD_KEYS = ("max_drop_pp", "max_increase_pct", "min_value", "max_value")
SEVERITIES = ("warn", "fail")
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


@dataclass
class Policy:
    version: int
    name: str
    require_comparable: bool
    rules: list[Rule]
    approval: dict
    raw: dict = field(default_factory=dict)
    budget: dict = field(default_factory=dict)       # 선택: head 실행 총 사용량 상한(max_run_tokens, max_run_cost_usd, severity)
    small_drop: dict = field(default_factory=lambda: dict(smalldrop.DEFAULTS))   # 선택: 작은 하락을 warn 으로 낮추는 설정(arg/smalldrop.py). 없으면 꺼짐

    @property
    def thresholds_approved(self) -> bool:
        return bool(self.approval.get("thresholds_approved"))


def load(path_or_dict) -> Policy:
    """YAML/JSON 파일 또는 dict 에서 정책을 읽고 검증한다. 잘못되면 PolicyError(이유 포함)."""
    if isinstance(path_or_dict, (str, pathlib.Path)):
        text = pathlib.Path(path_or_dict).read_text(encoding="utf-8")
        data = yaml.safe_load(text)
    else:
        data = path_or_dict
    if not isinstance(data, dict):
        raise PolicyError("정책은 매핑(YAML 객체)이어야 한다")
    if data.get("version") != 1:
        raise PolicyError(f"지원하지 않는 정책 version: {data.get('version')!r} (지원: 1)")
    approval = data.get("approval") or {}
    if not isinstance(approval, dict):
        raise PolicyError("approval 은 매핑이어야 한다")
    rules_raw = data.get("rules")
    if not isinstance(rules_raw, list) or not rules_raw:
        raise PolicyError("rules 는 비어 있지 않은 목록이어야 한다")
    rules: list[Rule] = []
    for i, r in enumerate(rules_raw):
        if not isinstance(r, dict):
            raise PolicyError(f"rules[{i}] 는 매핑이어야 한다")
        metric = r.get("metric")
        if metric not in ALL_METRICS:
            raise PolicyError(f"rules[{i}].metric {metric!r} 는 알 수 없다 (허용: {sorted(ALL_METRICS)})")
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
        sev = r.get("severity", "fail")
        if sev not in SEVERITIES:
            raise PolicyError(f"rules[{i}].severity 는 {SEVERITIES} 중 하나")
        wm = r.get("when_missing", "skip")
        if wm not in WHEN_MISSING:
            raise PolicyError(f"rules[{i}].when_missing 는 {WHEN_MISSING} 중 하나")
        if "when_missing" in r and not r.get("optional", False):
            raise PolicyError(f"rules[{i}]: when_missing 은 optional: true 인 규칙에만 쓴다(필수 지표는 값이 없으면 항상 fail)")
        rules.append(Rule(metric, k, float(r[k]), sev, bool(r.get("optional", False)), wm))
    budget = data.get("budget") or {}
    if not isinstance(budget, dict) or set(budget) - {"max_run_tokens", "max_run_cost_usd", "severity"}:
        raise PolicyError("budget 은 max_run_tokens, max_run_cost_usd, severity 만 가진 매핑이어야 한다")
    for k in ("max_run_tokens", "max_run_cost_usd"):
        if k in budget and (isinstance(budget[k], bool) or not isinstance(budget[k], (int, float)) or budget[k] <= 0):
            raise PolicyError(f"budget.{k} 는 0 보다 큰 숫자여야 한다")
    if budget.get("severity", "fail") not in SEVERITIES:
        raise PolicyError(f"budget.severity 는 {SEVERITIES} 중 하나")
    return Policy(1, str(data.get("name", "policy")), bool(data.get("require_comparable", True)), rules, approval, data, dict(budget),
                  smalldrop.normalize(data.get("small_drop")))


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

    def add(rule, severity, message, enforced=True):
        reasons.append({"rule": rule, "severity": severity, "message": message, "enforced": enforced})

    # 1) 항상 차단하는 오류: 형식·비교 불가·필수 지표 누락
    if not isinstance(res, dict) or "comparison" not in res or "head" not in res:
        add("input", "fail", "비교 결과 JSON 형식이 올바르지 않다(comparison/head 없음)")
        return _finish(policy, reasons, approved_dataset=False)
    comp = res["comparison"].get("comparability", {})
    if policy.require_comparable and not comp.get("comparable", False):
        add("comparable", "fail", "비교 불가: " + "; ".join(comp.get("reasons", ["이유 미상"])))
    # 2) 승인 상태
    digest = (res["head"].get("dataset") or {}).get("digest")
    appr = policy.approval
    approved_dataset = bool(appr.get("dataset_digest")) and appr.get("dataset_digest") == digest
    if not appr.get("dataset_digest"):
        add("approval.dataset", "not_ready", "승인된 데이터셋이 없다(approval.dataset_digest 비어 있음)", enforced=True)
    elif appr["dataset_digest"] != digest:
        add("approval.dataset", "not_ready", f"평가에 쓴 데이터셋({digest})이 승인된 데이터셋({appr['dataset_digest']})과 다르다")
    if not policy.thresholds_approved:
        add("approval.thresholds", "not_ready", "threshold 가 승인되지 않았다(approval.thresholds_approved=false)")
    approved = approved_dataset and policy.thresholds_approved
    # 3) 지표 규칙: 승인 전에는 점수를 참고용(enforced=False)으로만 남긴다
    for rule in policy.rules:
        row = _row(res, rule.metric)
        if row is None or row.get("head") is None:
            if not rule.optional:
                add(f"metric.{rule.metric}", "fail", f"필수 지표 {rule.metric} 의 값이 없다(누락·미측정)")
            elif rule.when_missing != "skip" and row is not None:
                # 행이 아예 없으면(양쪽 모두 측정 안 함) 해당 없음으로 본다. 행은 있는데 head 값만 없으면 '모름'
                sev = "warn" if rule.when_missing == "warn" else "not_ready"
                add(f"metric.{rule.metric}", sev, f"{rule.metric} 미측정: head 값이 없어 규칙을 판정하지 못했다{_MISSING_HINT.get(rule.metric, '')}. 통과로 보지 않는다",
                    enforced=approved or sev == "not_ready")
            continue
        both_zero = row.get("base") == 0 and row.get("head") == 0        # 예: 규칙만 쓴 실행·무료 모델 — 변화 없음
        if rule.threshold_key in ("max_drop_pp", "max_increase_pct") and row.get("change") is None and rule.when_missing != "skip" and not both_zero:
            sev = "warn" if rule.when_missing == "warn" else "not_ready"
            add(f"metric.{rule.metric}", sev, f"{rule.metric} 변화량을 계산할 수 없다(base 값이 없거나 0). 통과로 보지 않는다",
                enforced=approved or sev == "not_ready")
            continue
        msg = _violation(rule, row)
        if msg:
            sev = rule.severity
            if sev == "fail" and rule.threshold_key == "max_drop_pp":
                adj = smalldrop.adjust(rule.metric, row, rule.threshold, res.get("cases_diff"), policy.small_drop)
                if adj:
                    sev, why = adj
                    msg = f"{msg} -> {why}"
            add(f"metric.{rule.metric}", sev, msg, enforced=approved)
    _budget_check(res, policy, reasons, approved)
    return _finish(policy, reasons, approved)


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
            reasons.append({"rule": "budget.run_tokens", "severity": "not_ready", "enforced": True,
                            "message": "토큰 상한이 있는데 head 실행의 토큰 합계(에이전트·판정)를 모른다(미측정)"})
        else:
            total = agent_t + judge_t
            if total > b["max_run_tokens"]:
                reasons.append({"rule": "budget.run_tokens", "severity": sev, "enforced": approved,
                                "message": f"head 실행 토큰 {total:,} > 상한 {b['max_run_tokens']:,} (에이전트 {agent_t:,} + 판정 {judge_t:,})"})
    if "max_run_cost_usd" in b:
        from . import judge_usage as ju
        agent_c, judge_c = usage.get("total_cost"), ju.judge_cost(ev)            # 판정 = 메인 + 교차
        if agent_c is None or judge_c is None:
            reasons.append({"rule": "budget.run_cost", "severity": "not_ready", "enforced": True,
                            "message": "비용 상한이 있는데 head 실행 비용을 알 수 없다(가격 미등록 모델). 0원이 아니라 '모름'이므로 통과시키지 않는다"})
        else:
            total = agent_c + (judge_c or 0.0)
            if total > b["max_run_cost_usd"]:
                reasons.append({"rule": "budget.run_cost", "severity": sev, "enforced": approved,
                                "message": f"head 실행 비용 ${total:.6f} > 상한 ${b['max_run_cost_usd']:g} (에이전트 ${agent_c:.6f} + 판정 ${(judge_c or 0.0):.6f})"})


def _finish(policy: Policy, reasons: list[dict], approved_dataset: bool = False, approved: bool | None = None) -> dict:
    approved = approved_dataset if approved is None else approved
    decision = "pass"
    for r in reasons:
        sev = r["severity"]
        if sev == "fail" and not r["enforced"]:
            continue      # 승인 전 threshold 위반은 참고용
        if PRECEDENCE[sev] > PRECEDENCE[decision]:
            decision = sev
    return {"decision": decision, "exit_code": EXIT_CODE[decision], "approved": approved,
            "policy": {"name": policy.name, "version": policy.version}, "reasons": reasons}


def markdown(result: dict) -> str:
    icon = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "not_ready": "NOT READY"}[result["decision"]]
    lines = [f"**ARG release 결정: {icon}** (정책 `{result['policy']['name']}` v{result['policy']['version']}, 승인 {'완료' if result['approved'] else '전'})", ""]
    if not result["reasons"]:
        lines.append("- 위반 없음")
    for r in result["reasons"]:
        tag = "" if r["enforced"] else " _(참고: 승인 전이라 차단하지 않음)_"
        lines.append(f"- [{r['severity']}] `{r['rule']}`: {r['message']}{tag}")
    return "\n".join(lines)


def dump(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False, indent=1)
