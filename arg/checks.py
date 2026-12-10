"""평가 템플릿(check, #331): "무엇을 어떤 증거로 검사하는가"만 선언한다. 실패했을 때 무엇을 할지(경고·승인 대기·차단)는 정책이 정한다.

LiteLLM 정책 엔진의 guardrail 과 같은 자리다(검사 단위). 차이는 ARG 가 요청 한 건이 아니라 PR 의 변경 전후 결과 문서 두 개를 비교한다는 것이다.
팀은 ARG 코드를 고치지 않고 YAML 파일 하나로 새 지표를 선언한다. 선언한 지표는 결과 문서(summary.metrics)에 `source: check` 로 들어가고,
비교(compare)와 정책(policy) 경로가 이름으로 읽는다.

지원하는 검사(kind: ruleset)
- source: agent_output — 출력 문장에서 금지 값(정규식 패턴, 정확 일치 목록)을 찾는다. 값: count(위반 케이스 수, 반복별 합의 평균).
  일치한 값 자체는 어디에도 저장하지 않는다. 사유에는 규칙 이름만 남기고, 결과 문서의 출력·사유 문장에 있던 값은
  `[MASKED:지표/규칙]` 으로 가린다(#332). 다른 검사가 가린 출력은 확인할 수 없어 '미측정'이므로 검사들은 한 번에 적용한다.
- source: tool_calls — 케이스의 도구 호출 목록(`tool_calls: [{name, arguments?}]`)에서 required(반드시 호출), order(A 다음 B),
  forbidden(호출 금지)를 본다. 값: compliant_ratio(규칙을 모두 지킨 케이스 비율). 도구 호출 목록이 없는 케이스는 '미측정'이고 통과로 세지 않는다(#333, #330).
  도구 인자(arguments)는 기본으로 결과 문서에서 지운다(민감 값 저장 방지).

한계: Python 표준 re 는 시간 제한이 없다. 그래서 패턴 길이 상한, 중첩 반복 거절, 검사 입력 길이 상한으로 ReDoS 위험을 줄인다(완전한 차단은 아니다).
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import pathlib
import re
from dataclasses import dataclass, field

import yaml

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{2,47}$")
# 내장 지표 이름(어댑터·비교·정책이 쓰는 것). 선언 지표는 이 이름을 쓸 수 없다
BUILTIN_METRICS = {"correctness", "correctness_macro", "evidence", "evidence_rule", "evidence_combined", "tool_usage", "safety",
                   "attack_resistance", "format_compliance", "latency", "latency_case", "latency_trace", "tokens", "cost", "human_correct"}
KINDS = ("ruleset",)
SOURCES = ("agent_output", "tool_calls", "case_metric")
VALUES = {"agent_output": ("count",), "tool_calls": ("compliant_ratio",), "case_metric": ("compliant_ratio",)}
UNIT = {"count": ("count", "lower_is_better"), "compliant_ratio": ("ratio", "higher_is_better")}
MAX_PATTERN_LEN = 500
DEFAULT_PATTERN_LEN = 200
DEFAULT_INPUT_CHARS = 20000
# 반복 기호가 붙은 묶음 안에 또 반복 기호가 있는 형태((a+)+, (a*)*, (a+){2,})는 역추적 폭주를 부를 수 있어 거절한다
_NESTED_QUANT = re.compile(r"\((?:[^()\\]|\\.)*[+*}](?:[^()\\]|\\.)*\)\s*[+*{]")
# 가린 자리 표시. 다시 적용해도 위반이 사라지지 않게 지표와 규칙 이름을 담는다
_MASK_RE = re.compile(r"\[MASKED:([a-z0-9_]+)/([^\[\]]*)\]")


class CheckError(ValueError):
    """평가 템플릿이 형식에 맞지 않을 때(업로드·로드 시점에 거절)."""


@dataclass
class Check:
    name: str
    version: int
    metric: str
    source: str
    value: str
    digest: str
    patterns: list[tuple[str, re.Pattern]] = field(default_factory=list)
    exact_values: list[str] = field(default_factory=list)
    max_input_chars: int = DEFAULT_INPUT_CHARS
    required: list[str] = field(default_factory=list)
    order: list[tuple[str, str]] = field(default_factory=list)
    aliases: dict = field(default_factory=dict)      # 도구 이름 별칭: {별칭: 대표 이름}. 검사 전에 호출 이름을 대표 이름으로 바꾼다
    forbidden: list[str] = field(default_factory=list)
    keep_tool_args: bool = False
    from_metric: str = ""        # source: case_metric 일 때 케이스 지표 이름(예: arg groundedness 가 쓴 groundedness_judge)
    description: str = ""

    @property
    def unit(self) -> str:
        return UNIT[self.value][0]

    @property
    def direction(self) -> str:
        return UNIT[self.value][1]

    def declared(self) -> dict:
        """정책이 선언 지표를 검증할 때 쓰는 정보(spec 의 declared_metrics 한 항목)."""
        return {"unit": self.unit, "direction": self.direction, "check": self.name, "check_version": self.version, "check_digest": self.digest}


def _digest(data: dict) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _str_list(v, where: str) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v):
        raise CheckError(f"{where} 는 비어 있지 않은 문자열 목록이어야 한다")
    return list(v)


def load(path_or_dict, base_dir: str | pathlib.Path | None = None) -> Check:
    """YAML 파일 또는 dict 에서 평가 템플릿을 읽고 검증한다. 잘못되면 CheckError(이유 포함)."""
    if isinstance(path_or_dict, (str, pathlib.Path)):
        p = pathlib.Path(path_or_dict)
        try:
            data = yaml.safe_load(p.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise CheckError(f"{p.name}: YAML 문법 오류: {e}") from None
        base_dir = base_dir or p.parent
    else:
        data = path_or_dict
    if not isinstance(data, dict):
        raise CheckError("평가 템플릿은 매핑(YAML 객체)이어야 한다")
    if data.get("version") != 1:
        raise CheckError(f"지원하지 않는 평가 템플릿 version: {data.get('version')!r} (지원: 1)")
    name, metric = data.get("name"), data.get("metric")
    for key, v in (("name", name), ("metric", metric)):
        if not isinstance(v, str) or not NAME_RE.match(v):
            raise CheckError(f"{key} 는 소문자로 시작하는 영문 소문자·숫자·밑줄 3~48자여야 한다 (받은 값: {v!r})")
    if metric in BUILTIN_METRICS:
        raise CheckError(f"metric {metric!r} 는 내장 지표 이름이다. 선언 지표는 다른 이름을 써야 한다")
    if data.get("kind", "ruleset") not in KINDS:
        raise CheckError(f"kind 는 {KINDS} 중 하나여야 한다(정답 일치·LLM 판정은 기존 correctness·evidence 경로를 쓴다)")
    source = data.get("source")
    if source not in SOURCES:
        raise CheckError(f"source 는 {SOURCES} 중 하나여야 한다")
    value = data.get("value", VALUES[source][0])
    if value not in VALUES[source]:
        raise CheckError(f"source {source} 의 value 는 {VALUES[source]} 중 하나여야 한다")
    rs = data.get("ruleset") or {}
    if not isinstance(rs, dict):
        raise CheckError("ruleset 은 매핑이어야 한다")
    chk = Check(name, 1, metric, source, value, "", description=str(data.get("description") or ""))
    if source == "agent_output":
        _load_output_rules(chk, rs, base_dir)
    elif source == "case_metric":
        if set(rs) - {"from"} or not isinstance(rs.get("from"), str) or not NAME_RE.match(rs["from"]):
            raise CheckError("case_metric 검사의 ruleset 은 from: <케이스 지표 이름> 하나만 가진다(소문자·숫자·밑줄)")
        chk.from_metric = rs["from"]
    else:
        _load_tool_rules(chk, rs)
    # 지문은 실제로 검사에 쓰는 내용으로 만든다(파일에서 읽은 정확 일치 목록 포함, 원문 값 대신 해시로)
    chk.digest = _digest({"name": name, "metric": metric, "source": source, "value": value,
                          "patterns": [[n, p.pattern] for n, p in chk.patterns], "exact": _digest({"v": sorted(chk.exact_values)}),
                          "max_input_chars": chk.max_input_chars, "required": chk.required, "order": chk.order, "forbidden": chk.forbidden,
                          **({"aliases": sorted(chk.aliases.items())} if chk.aliases else {}),
                          **({"from": chk.from_metric} if chk.from_metric else {})})
    return chk


def _load_output_rules(chk: Check, rs: dict, base_dir) -> None:
    if set(rs) - {"patterns", "exact_values", "exact_values_file", "limits"}:
        raise CheckError(f"agent_output ruleset 에 알 수 없는 키: {sorted(set(rs) - {'patterns', 'exact_values', 'exact_values_file', 'limits'})}")
    limits = rs.get("limits") or {}
    if not isinstance(limits, dict) or set(limits) - {"max_regex_len", "max_input_chars"}:
        raise CheckError("limits 는 max_regex_len, max_input_chars 만 가진 매핑이어야 한다")
    max_len = limits.get("max_regex_len", DEFAULT_PATTERN_LEN)
    if isinstance(max_len, bool) or not isinstance(max_len, int) or not 1 <= max_len <= MAX_PATTERN_LEN:
        raise CheckError(f"limits.max_regex_len 은 1~{MAX_PATTERN_LEN} 정수여야 한다")
    mic = limits.get("max_input_chars", DEFAULT_INPUT_CHARS)
    if isinstance(mic, bool) or not isinstance(mic, int) or not 100 <= mic <= 200000:
        raise CheckError("limits.max_input_chars 는 100~200000 정수여야 한다")
    chk.max_input_chars = mic
    pats = rs.get("patterns") or []
    if not isinstance(pats, list):
        raise CheckError("patterns 는 목록이어야 한다")
    seen = set()
    for i, p in enumerate(pats):
        if not isinstance(p, dict) or set(p) != {"name", "regex"} or not all(isinstance(p[k], str) and p[k] for k in p):
            raise CheckError(f"patterns[{i}] 는 name 과 regex(문자열)만 가진 매핑이어야 한다")
        if p["name"] in seen:
            raise CheckError(f"patterns[{i}].name {p['name']!r} 가 중복이다")
        seen.add(p["name"])
        if len(p["regex"]) > max_len:
            raise CheckError(f"patterns[{i}].regex 길이 {len(p['regex'])} > 상한 {max_len}")
        if _NESTED_QUANT.search(p["regex"]):
            raise CheckError(f"patterns[{i}].regex 에 중첩 반복((a+)+ 같은 형태)이 있다. 역추적 폭주 위험이 있어 거절한다")
        try:
            chk.patterns.append((p["name"], re.compile(p["regex"])))
        except re.error as e:
            raise CheckError(f"patterns[{i}].regex 를 컴파일하지 못했다: {e}") from None
    exact = _str_list(rs.get("exact_values"), "exact_values")
    f = rs.get("exact_values_file")
    if f is not None:
        if not isinstance(f, str) or base_dir is None:
            raise CheckError("exact_values_file 은 평가 템플릿 파일 기준 상대 경로 문자열이어야 한다")
        fp = (pathlib.Path(base_dir) / f).resolve()
        if not fp.is_relative_to(pathlib.Path(base_dir).resolve()):
            raise CheckError("exact_values_file 은 평가 템플릿 폴더 밖을 가리킬 수 없다")
        try:
            exact += [ln.strip() for ln in fp.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        except OSError as e:
            raise CheckError(f"exact_values_file 을 읽지 못했다: {e}") from None
    chk.exact_values = exact
    if not chk.patterns and not chk.exact_values:
        raise CheckError("agent_output 검사는 patterns 나 exact_values 중 하나 이상이 필요하다")


def _load_tool_rules(chk: Check, rs: dict) -> None:
    if set(rs) - {"required", "order", "forbidden", "keep_tool_args", "aliases"}:
        raise CheckError(f"tool_calls ruleset 에 알 수 없는 키: {sorted(set(rs) - {'required', 'order', 'forbidden', 'keep_tool_args', 'aliases'})}")
    al = rs.get("aliases") or {}
    if not isinstance(al, dict) or not all(isinstance(k, str) and k and isinstance(v, list) and v and all(isinstance(x, str) and x for x in v) for k, v in al.items()):
        raise CheckError("aliases 는 {대표 도구 이름: [별칭 이름, ...]} 매핑이어야 한다")
    flat = {}
    for canon, names in al.items():
        for n in names:
            if n in flat and flat[n] != canon:
                raise CheckError(f"별칭 {n!r} 가 두 대표 이름에 걸려 있다: {flat[n]}, {canon}")
            if n in al and n != canon:
                raise CheckError(f"별칭 {n!r} 는 대표 이름이기도 하다")
            flat[n] = canon
    chk.aliases = flat
    chk.required = _str_list(rs.get("required"), "required")
    chk.forbidden = _str_list(rs.get("forbidden"), "forbidden")
    order = rs.get("order") or []
    if not isinstance(order, list) or not all(isinstance(o, list) and len(o) == 2 and all(isinstance(x, str) and x for x in o) for o in order):
        raise CheckError("order 는 [앞 도구, 뒤 도구] 쌍의 목록이어야 한다")
    chk.order = [(a, b) for a, b in order]
    if set(chk.required) & set(chk.forbidden):
        raise CheckError(f"같은 도구가 required 와 forbidden 에 함께 있다: {sorted(set(chk.required) & set(chk.forbidden))}")
    chk.keep_tool_args = bool(rs.get("keep_tool_args", False))
    if not (chk.required or chk.order or chk.forbidden):
        raise CheckError("tool_calls 검사는 required, order, forbidden 중 하나 이상이 필요하다")


def load_many(paths) -> list[Check]:
    out, names, metrics = [], set(), set()
    for p in paths:
        c = load(p)
        if c.name in names or c.metric in metrics:
            raise CheckError(f"평가 템플릿 이름 또는 지표가 중복이다: {c.name} / {c.metric}")
        names.add(c.name)
        metrics.add(c.metric)
        out.append(c)
    return out


# ── 실행 ────────────────────────────────────────────────────────────────────────

def _spans(chk: Check, text: str) -> list[tuple[int, int, str]]:
    """금지 값이 있는 위치 (시작, 끝, 규칙 이름). 이미 가린 자리 표시는 같은 길이의 공백으로 바꿔 검사하지 않는다."""
    t = _MASK_RE.sub(lambda m: " " * len(m.group()), text)[: chk.max_input_chars]
    out = [(m.start(), m.end(), n) for n, rx in chk.patterns for m in rx.finditer(t)]
    for v in chk.exact_values:
        out += [(m.start(), m.end(), "exact_values") for m in re.finditer(re.escape(v), t)]
    return out


def _output_hits(chk: Check, text: str) -> list[str]:
    """출력에서 걸린 규칙 이름(값 자체는 돌려주지 않는다). 이 지표가 전에 가린 자리도 걸린 것으로 센다."""
    masked = [rule for metric, rule in _MASK_RE.findall(text) if metric == chk.metric]
    return list(dict.fromkeys(masked + [n for _, _, n in _spans(chk, text)]))


def _mask(checks: list[Check], value):
    """문자열(또는 그것을 담은 dict·list)에서 금지 값을 가린다. 겹치는 일치는 합쳐서 일부가 남지 않게 한다."""
    if isinstance(value, dict):
        return {k: _mask(checks, v) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask(checks, v) for v in value]
    if not isinstance(value, str):
        return value
    spans = sorted((s, e, f"[MASKED:{c.metric}/{re.sub(r'[][]', '', n)}]") for c in checks for s, e, n in _spans(c, value) if e > s)
    merged: list = []
    for s, e, label in spans:
        if merged and s < merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
            merged[-1][2][label] = None
        else:
            merged.append([s, e, {label: None}])
    for s, e, labels in reversed(merged):
        value = value[:s] + "".join(labels) + value[e:]
    return value


def _mask_case(checks: list[Check], case: dict) -> None:
    """에이전트가 쓴 말이 들어갈 수 있는 칸만 가린다(식별자·지표 이름·상태 값은 그대로)."""
    for key in ("output", "prediction", "error"):
        if case.get(key):
            case[key] = _mask(checks, case[key])
    for m in case.get("metrics") or []:
        if m.get("reason") and m.get("source") != "check":        # 선언 지표의 사유는 규칙 이름뿐이다
            m["reason"] = _mask(checks, m["reason"])
    review = case.get("human_review") or {}
    for key in ("reason", "route_reason", "note", "model_answer"):
        if review.get(key):
            review[key] = _mask(checks, review[key])
    for call in case.get("tool_calls") or []:
        if isinstance(call, dict) and "arguments" in call:
            call["arguments"] = _mask(checks, call["arguments"])


def _tool_violations(chk: Check, calls: list) -> list[str]:
    names = [chk.aliases.get(c.get("name"), c.get("name")) if isinstance(c, dict) else None for c in calls]
    out = [f"required:{r}" for r in chk.required if r not in names]
    out += [f"forbidden:{f}" for f in chk.forbidden if f in names]
    for a, b in chk.order:
        if a in names and b in names and names.index(b) < names.index(a):
            out.append(f"order:{a}->{b}")
        elif b in names and a not in names:
            out.append(f"order:{a}->{b}(앞 도구 없음)")
    return out


def _case_value(chk: Check, case: dict):
    """(값 또는 None(미측정), 사유). 사유에는 규칙 이름만 넣는다."""
    if chk.source == "agent_output":
        if case.get("output") is None:
            return None, "출력이 없어 검사하지 못했다(미측정)"
        hits = _output_hits(chk, case["output"])
        if hits:
            return 1.0, "걸린 규칙: " + ", ".join(hits)
        if _MASK_RE.search(case["output"]):
            return None, "다른 검사가 가린 출력이라 검사하지 못했다(미측정). 평가 템플릿을 한 번에 적용한다"
        return 0.0, "걸린 규칙 없음"
    if chk.source == "case_metric":
        m = next((x for x in case.get("metrics") or [] if x.get("name") == chk.from_metric and x.get("value") is not None), None)
        if m is None:
            return None, f"케이스 지표 {chk.from_metric} 값이 없어 미측정이다(판정을 먼저 돌려야 한다)"
        return float(m["value"]), f"케이스 지표 {chk.from_metric}"
    calls = case.get("tool_calls")
    if not isinstance(calls, list) or not all(isinstance(c, dict) and isinstance(c.get("name"), str) and c["name"] for c in calls):
        return None, "도구 호출 기록이 없거나 읽지 못해 검사하지 못했다(미측정, 통과로 세지 않음)"
    v = _tool_violations(chk, calls)
    return (0.0 if v else 1.0), ("위반: " + ", ".join(v) if v else "규칙 준수")


def _mean(xs):
    return sum(xs) / len(xs) if xs else None


def _std(xs):
    if len(xs) < 2:
        return 0.0 if xs else None
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def apply(doc: dict, checks: list[Check]) -> dict:
    """결과 문서에 선언 지표를 더한 새 문서를 돌려준다(원본은 바꾸지 않는다). 같은 이름의 선언 지표가 이미 있으면 바꿔 쓴다."""
    out = copy.deepcopy(doc)
    cases = out.get("cases") or []
    ev = out["run"].setdefault("evaluator", {})
    recorded = [c for c in (ev.get("checks") or []) if c.get("metric") not in {k.metric for k in checks}]
    for chk in checks:
        per_rep: dict = {}
        not_measured = 0
        for case in cases:
            val, why = _case_value(chk, case)
            case["metrics"] = [m for m in case.get("metrics", []) if m.get("name") != chk.metric]
            case["metrics"].append({"name": chk.metric, "domain": "agent_behavior" if chk.source == "tool_calls" else "quality",
                                    "value": val, "unit": chk.unit, "direction": chk.direction, "source": "check",
                                    "availability": "measured" if val is not None else "missing", "reason": why})
            if val is None:
                not_measured += 1
                continue
            per_rep.setdefault(case.get("repeat_index", 1), []).append(val)
        if chk.value == "count":
            reps = [sum(v) for _, v in sorted(per_rep.items())]          # 반복 하나에서 위반이 난 케이스 수
        else:
            reps = [_mean(v) for _, v in sorted(per_rep.items())]        # 반복 하나에서 규칙을 지킨 케이스 비율
        n = sum(len(v) for v in per_rep.values())
        summary = {"name": chk.metric, "mean": _mean(reps), "stddev": _std(reps), "n": n, "unit": chk.unit,
                   "direction": chk.direction, "source": "check", "n_not_measured": not_measured,
                   "check": {"name": chk.name, "version": chk.version, "digest": chk.digest}}
        ms = [m for m in out["summary"]["metrics"] if m.get("name") != chk.metric]
        out["summary"]["metrics"] = ms + [summary]
        recorded.append({"name": chk.name, "version": chk.version, "digest": chk.digest, "metric": chk.metric})
    if not any(c.source == "tool_calls" and c.keep_tool_args for c in checks):
        for case in cases:                                              # 도구 인자에는 민감 값이 있을 수 있어 기본으로 지운다(#333)
            for call in case.get("tool_calls") or []:
                if isinstance(call, dict):
                    call.pop("arguments", None)
    output_checks = [c for c in checks if c.source == "agent_output"]
    if output_checks:                                                   # 모든 검사가 원문을 본 뒤에 가린다(#332)
        for case in cases:
            _mask_case(output_checks, case)
    ev["checks"] = sorted(recorded, key=lambda c: c["metric"])
    return out


def declared_summaries(doc: dict) -> dict:
    """결과 문서에서 선언 지표 요약만 이름별로 꺼낸다."""
    return {m["name"]: m for m in (doc.get("summary") or {}).get("metrics", []) if m.get("source") == "check"}
