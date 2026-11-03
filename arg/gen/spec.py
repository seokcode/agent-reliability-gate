"""생성형 평가 명세(spec) — 읽기와 검증. 컬럼 수에는 제한이 없다(예시 형식일 뿐이며 버전 필드로 바꿀 수 있다).

명세 한 장이 정하는 것: 이름·시드·개수, 컬럼(이름·타입·범위·가중치), 컬럼 사이 제약식, 케이스 모드 비율,
입력을 에이전트에게 보여 줄 글로 바꾸는 render 템플릿, 정답을 만드는 오라클, 오라클을 검증하는 자료(known/properties/labels).
범위의 min/max 와 길이는 숫자 또는 앞선 컬럼을 쓰는 식(예: `max: n`)이다. 파일은 YAML 또는 JSON."""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
from dataclasses import dataclass, field

from . import expr

SPEC_VERSION = 1
TYPES = ("int", "float", "bool", "choice", "str")
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
WARN_COUNT = 100_000      # 이 값을 넘으면 오류가 아니라 경고 + 재확인(CLI). 한도를 정하는 것은 사용자다(#160)
DEFAULT_MODES = {"random": 0.8, "edge": 0.2}


class SpecError(ValueError):
    """명세가 형식에 맞지 않을 때(이유 포함)."""


@dataclass
class Column:
    name: str
    type: str
    opts: dict


@dataclass
class Spec:
    name: str
    seed: int
    count: int
    columns: list[Column]
    constraints: list[str] = field(default_factory=list)
    modes: dict = field(default_factory=lambda: dict(DEFAULT_MODES))
    render: str | None = None
    oracle: dict | None = None
    oracle_alt: dict | None = None
    known: list[dict] = field(default_factory=list)
    properties: list[str] = field(default_factory=list)
    labels: list[str] | None = None
    unique: bool = False
    max_tries: int = 1000
    raw: dict = field(default_factory=dict)

    @property
    def digest(self) -> str:
        return hashlib.sha256(json.dumps(self.raw, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _bound(v, where, prior: set[str]):
    """숫자 또는 앞선 컬럼만 쓰는 식."""
    if isinstance(v, bool):
        raise SpecError(f"{where}: 숫자 또는 식이어야 한다")
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        try:
            used = expr.names(v)
        except expr.ExprError as e:
            raise SpecError(f"{where}: {e}") from None
        bad = used - prior
        if bad:
            raise SpecError(f"{where}: 앞에서 정의되지 않은 컬럼을 썼다: {sorted(bad)}")
        return v
    raise SpecError(f"{where}: 숫자 또는 식이어야 한다")


def load(path_or_dict) -> Spec:
    if isinstance(path_or_dict, (str, pathlib.Path)):
        text = pathlib.Path(path_or_dict).read_text(encoding="utf-8")
        if str(path_or_dict).lower().endswith(".json"):
            data = json.loads(text)
        else:
            import yaml
            data = yaml.safe_load(text)
    else:
        data = path_or_dict
    if not isinstance(data, dict):
        raise SpecError("명세는 매핑(객체)이어야 한다")
    if data.get("version") != SPEC_VERSION:
        raise SpecError(f"지원하지 않는 명세 version: {data.get('version')!r} (지원: {SPEC_VERSION})")
    name = data.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", name):
        raise SpecError("name 은 영문·숫자·_- 1~64자여야 한다")
    seed, count = data.get("seed"), data.get("count")
    if not isinstance(seed, int) or isinstance(seed, bool) or not (0 <= seed <= 0xFFFFFFFF):
        raise SpecError("seed 는 0~4294967295 정수여야 한다(32비트 MT19937 시드)")
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        raise SpecError("count 는 1 이상의 정수여야 한다")
    cols_raw = data.get("columns")
    if not isinstance(cols_raw, list) or not cols_raw:
        raise SpecError("columns 는 비어 있지 않은 목록이어야 한다(개수 제한은 없다)")
    cols: list[Column] = []
    seen: set[str] = set()
    for i, c in enumerate(cols_raw):
        if not isinstance(c, dict):
            raise SpecError(f"columns[{i}] 는 매핑이어야 한다")
        cn, ct = c.get("name"), c.get("type")
        if not isinstance(cn, str) or not NAME_RE.match(cn):
            raise SpecError(f"columns[{i}].name 은 식별자여야 한다: {cn!r}")
        if cn in seen:
            raise SpecError(f"컬럼 이름 중복: {cn}")
        if ct not in TYPES:
            raise SpecError(f"columns[{i}].type {ct!r} 는 알 수 없다 (허용: {TYPES})")
        opts = {k: v for k, v in c.items() if k not in ("name", "type")}
        w = f"columns[{i}]({cn})"
        if ct in ("int", "float"):
            opts["min"] = _bound(opts.get("min", 0), f"{w}.min", seen)
            opts["max"] = _bound(opts.get("max", 100 if ct == "int" else 1), f"{w}.max", seen)
            if ct == "float":
                dec = opts.get("decimals", 3)
                if not isinstance(dec, int) or isinstance(dec, bool) or not (0 <= dec <= 12):
                    raise SpecError(f"{w}.decimals 는 0~12 정수")
                opts["decimals"] = dec
        elif ct == "bool":
            p = opts.get("p", 0.5)
            if not isinstance(p, (int, float)) or isinstance(p, bool) or not (0 <= p <= 1):
                raise SpecError(f"{w}.p 는 0~1")
            opts["p"] = float(p)
        elif ct == "choice":
            vals = opts.get("values")
            if not isinstance(vals, list) or not vals or any(isinstance(v, (list, dict)) for v in vals):
                raise SpecError(f"{w}.values 는 비어 있지 않은 값 목록이어야 한다")
            wt = opts.get("weights")
            if wt is not None and (not isinstance(wt, list) or len(wt) != len(vals)
                                   or any(not isinstance(x, (int, float)) or isinstance(x, bool) or x < 0 for x in wt)
                                   or sum(wt) <= 0):
                raise SpecError(f"{w}.weights 는 values 와 같은 길이의 0 이상 숫자(합 > 0)여야 한다")
        else:  # str
            ln = opts.get("length", [1, 8])
            if isinstance(ln, (int, str)) and not isinstance(ln, bool):
                ln = [ln, ln]
            if not isinstance(ln, list) or len(ln) != 2:
                raise SpecError(f"{w}.length 는 숫자/식 또는 [최소, 최대]")
            opts["length"] = [_bound(ln[0], f"{w}.length[0]", seen), _bound(ln[1], f"{w}.length[1]", seen)]
            al = opts.get("alphabet", "abcdefghijklmnopqrstuvwxyz")
            if not isinstance(al, str) or not al or len(al) > 256:
                raise SpecError(f"{w}.alphabet 은 1~256자 문자열")
            opts["alphabet"] = al
        cols.append(Column(cn, ct, opts))
        seen.add(cn)
    names_all = {c.name for c in cols}
    cons = data.get("constraints") or []
    if not isinstance(cons, list):
        raise SpecError("constraints 는 식 문자열의 목록")
    for i, s in enumerate(cons):
        try:
            bad = expr.names(s) - names_all
        except expr.ExprError as e:
            raise SpecError(f"constraints[{i}]: {e}") from None
        if bad:
            raise SpecError(f"constraints[{i}]: 모르는 컬럼 {sorted(bad)}")
    modes = data.get("modes") or dict(DEFAULT_MODES)
    if (not isinstance(modes, dict) or not modes or set(modes) - {"random", "edge"}
            or any(not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0 for v in modes.values())
            or sum(modes.values()) <= 0):
        raise SpecError("modes 는 {random: 가중치, edge: 가중치} (0 이상, 합 > 0)")
    render = data.get("render")
    if render is not None:
        if not isinstance(render, str):
            raise SpecError("render 는 문자열")
        bad = set(re.findall(r"\{(\w+)\}", render)) - names_all
        if bad:
            raise SpecError(f"render 에 모르는 컬럼: {sorted(bad)}")
    props = data.get("properties") or []
    if not isinstance(props, list):
        raise SpecError("properties 는 식 문자열의 목록(변수: 컬럼 이름 + output)")
    for i, s in enumerate(props):
        try:
            bad = expr.names(s) - names_all - {"output"}
        except expr.ExprError as e:
            raise SpecError(f"properties[{i}]: {e}") from None
        if bad:
            raise SpecError(f"properties[{i}]: 모르는 이름 {sorted(bad)}")
    known = data.get("known") or []
    if not isinstance(known, list) or any(not isinstance(k, dict) or "input" not in k or "expected" not in k for k in known):
        raise SpecError("known 은 {input: {...}, expected: ...} 의 목록")
    labels = data.get("labels")
    if labels is not None and (not isinstance(labels, list) or not labels or any(not isinstance(x, str) for x in labels)):
        raise SpecError("labels 는 문자열 목록(닫힌 출력 집합)")
    mt = data.get("max_tries", 1000)
    if not isinstance(mt, int) or isinstance(mt, bool) or not (1 <= mt <= 100000):
        raise SpecError("max_tries 는 1~100000")
    for key in ("oracle", "oracle_alt"):
        o = data.get(key)
        if o is not None and (not isinstance(o, dict) or o.get("kind") not in ("expr", "python", "cmd")):
            raise SpecError(f"{key}.kind 는 expr | python | cmd")
        if isinstance(o, dict) and o.get("kind") == "expr":
            try:
                bad = expr.names(o.get("expr", "")) - names_all
            except expr.ExprError as e:
                raise SpecError(f"{key}.expr: {e}") from None
            if bad:
                raise SpecError(f"{key}.expr 에 모르는 컬럼: {sorted(bad)}")
    return Spec(name=name, seed=seed, count=count, columns=cols, constraints=list(cons), modes=dict(modes),
                render=render, oracle=data.get("oracle"), oracle_alt=data.get("oracle_alt"), known=list(known),
                properties=list(props), labels=labels, unique=bool(data.get("unique", False)), max_tries=mt, raw=data)
