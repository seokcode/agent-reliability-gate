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

QUALITY_METRICS = {"correctness", "correctness_macro", "evidence", "evidence_rule", "evidence_combined", "safety"}
ALL_METRICS = QUALITY_METRICS | {"latency", "latency_trace", "cost"}
THRESHOLD_KEYS = ("max_drop_pp", "max_increase_pct", "min_value", "max_value")
SEVERITIES = ("warn", "fail")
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


@dataclass
class Policy:
    version: int
    name: str
    require_comparable: bool
    rules: list[Rule]
    approval: dict
    raw: dict = field(default_factory=dict)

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
        rules.append(Rule(metric, k, float(r[k]), sev, bool(r.get("optional", False))))
    return Policy(1, str(data.get("name", "policy")), bool(data.get("require_comparable", True)), rules, approval, data)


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
            continue
        msg = _violation(rule, row)
        if msg:
            add(f"metric.{rule.metric}", rule.severity, msg, enforced=approved)
    return _finish(policy, reasons, approved)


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
