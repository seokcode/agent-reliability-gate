"""입력 케이스 생성기 — 순수 함수. 같은 명세(+시드)면 항상 같은 케이스가 나온다(네트워크·시계·전역 상태 없음).

케이스 i 는 case_seed(seed, i) 로 초기화한 MT19937 수열 하나만 쓴다(그래서 앞 케이스 개수가 바뀌어도 i 번째는 같다).
컬럼은 명세 순서대로 뽑고, 제약식을 어기면 같은 수열에서 처음부터 다시 뽑는다(최대 max_tries, 그래도 안 되면 SpecError)."""
from __future__ import annotations

import re

from . import expr
from .mt19937 import MT19937, case_seed
from .spec import Column, Spec, SpecError

GEN_VERSION = 1


def _num(v, env):
    return expr.evaluate(v, env) if isinstance(v, str) else v


def _int_edges(lo, hi):
    c = [lo, hi, lo + 1, hi - 1, 0, 1, -1]
    out, seen = [], set()
    for x in c:
        if lo <= x <= hi and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def _pick_edge(rng: MT19937, edges):
    return edges[rng.below(len(edges))]


def draw_column(rng: MT19937, col: Column, env: dict, edge: bool):
    o, t = col.opts, col.type
    use_edge = edge and rng.below(2) == 0
    if t == "int":
        lo, hi = int(_num(o["min"], env)), int(_num(o["max"], env))
        if hi < lo:
            raise expr.ExprError(f"{col.name}: 범위가 비었다 {lo}..{hi}")
        return _pick_edge(rng, _int_edges(lo, hi)) if use_edge else rng.randint(lo, hi)
    if t == "float":
        lo, hi, d = float(_num(o["min"], env)), float(_num(o["max"], env)), o["decimals"]
        if hi < lo:
            raise expr.ExprError(f"{col.name}: 범위가 비었다 {lo}..{hi}")
        if use_edge:
            c = [lo, hi] + ([0.0] if lo <= 0.0 <= hi else [])
            return round(_pick_edge(rng, c), d)
        return round(lo + (hi - lo) * rng.random(), d)
    if t == "bool":
        return bool(rng.below(2)) if use_edge else rng.random() < o["p"]
    if t == "choice":
        vals, wt = o["values"], o.get("weights")
        if use_edge:
            return vals[0] if rng.below(2) == 0 else vals[-1]
        return vals[rng.weighted_index(wt)] if wt else vals[rng.below(len(vals))]
    lo, hi = int(_num(o["length"][0], env)), int(_num(o["length"][1], env))
    if lo < 0 or hi < lo or hi > 10_000:
        raise expr.ExprError(f"{col.name}: 길이 범위가 올바르지 않다 {lo}..{hi}")
    n = _pick_edge(rng, [lo, hi]) if use_edge else rng.randint(lo, hi)
    al = o["alphabet"]
    return "".join(al[rng.below(len(al))] for _ in range(n))


def _mode(spec: Spec, rng: MT19937) -> str:
    keys = [k for k in ("random", "edge") if k in spec.modes]
    return keys[rng.weighted_index([spec.modes[k] for k in keys])]


def generate_input(spec: Spec, index: int) -> tuple[dict, str]:
    """index 번째 케이스의 입력(dict)과 모드를 만든다."""
    rng = MT19937(case_seed(spec.seed, index))
    mode = _mode(spec, rng)
    last = None
    for _ in range(spec.max_tries):
        env: dict = {}
        try:
            for col in spec.columns:
                env[col.name] = draw_column(rng, col, env, mode == "edge")
            if all(expr.evaluate(c, env) for c in spec.constraints):
                return env, mode
        except expr.ExprError as e:
            last = str(e)
            continue
    raise SpecError(f"케이스 {index}: 제약을 {spec.max_tries}번 시도해도 만족하지 못했다"
                    + (f" (마지막 오류: {last})" if last else ""))


def render(spec: Spec, inp: dict) -> str:
    if spec.render is None:
        return "\n".join(f"{c.name}: {_fmt(inp[c.name])}" for c in spec.columns)
    return re.sub(r"\{(\w+)\}", lambda m: _fmt(inp[m.group(1)]), spec.render)


def _fmt(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def generate_inputs(spec: Spec) -> list[dict]:
    """모든 케이스의 입력. unique 이면 같은 입력을 건너뛰고 다음 index 를 쓴다(결정적)."""
    out, seen, i, guard = [], set(), 0, 0
    while len(out) < spec.count:
        inp, mode = generate_input(spec, i)
        key = tuple(inp[c.name] for c in spec.columns)
        i += 1
        if spec.unique:
            guard += 1
            if key in seen:
                if guard > spec.count * 20 + 1000:
                    raise SpecError("unique 입력을 충분히 만들 수 없다(범위가 좁다)")
                continue
            seen.add(key)
        out.append({"index": i - 1, "mode": mode, "input": inp})
    return out
