"""안전한 식 계산기 — 명세의 범위·제약·오라클 식에 쓴다. eval()을 쓰지 않고 허용한 문법만 직접 계산한다.

허용: 숫자·문자열·불리언 상수, 컬럼 이름, 산술(+ - * / // %), 비교, and/or/not, in/not in, `A if C else B`,
튜플·리스트 리터럴, 함수 abs/min/max/len/round/int/float/str/sum/sorted.
막는 것: 속성 접근, 첨자, 거듭제곱, 람다, 컴프리헨션, 문자열·리스트 곱(메모리 폭주 방지), 그 밖의 호출.
식은 신뢰할 수 없는 입력으로 보고 노드 수(200)와 결과 크기를 제한한다."""
from __future__ import annotations

import ast
import operator

MAX_NODES = 200
MAX_SEQ = 10_000


class ExprError(ValueError):
    pass


_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
_CMP = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
        ast.Gt: operator.gt, ast.GtE: operator.ge, ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b}
_FUNCS = {"abs": abs, "min": min, "max": max, "len": len, "round": round, "int": int, "float": float, "str": str,
          "sum": sum, "sorted": sorted}


def parse(src: str):
    if not isinstance(src, str) or not src.strip():
        raise ExprError("식이 비었다")
    try:
        tree = ast.parse(src.strip(), mode="eval")
    except SyntaxError as e:
        raise ExprError(f"식 문법 오류: {e.msg}") from None
    if sum(1 for _ in ast.walk(tree)) > MAX_NODES:
        raise ExprError(f"식이 너무 길다(노드 {MAX_NODES}개 초과)")
    _check(tree.body)
    return tree.body


def names(src_or_node) -> set[str]:
    node = parse(src_or_node) if isinstance(src_or_node, str) else src_or_node
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and n.id not in _FUNCS}


def _check(n):
    ok = (ast.Constant, ast.Name, ast.BoolOp, ast.BinOp, ast.UnaryOp, ast.Compare, ast.IfExp, ast.Tuple, ast.List,
          ast.Call, ast.And, ast.Or, ast.Not, ast.USub, ast.UAdd, ast.Load)
    for c in ast.walk(n):
        if isinstance(c, ast.BinOp) and type(c.op) not in _BIN:
            raise ExprError(f"허용하지 않는 연산: {type(c.op).__name__}")
        if isinstance(c, ast.Compare) and any(type(o) not in _CMP for o in c.ops):
            raise ExprError("허용하지 않는 비교 연산")
        if isinstance(c, ast.Call):
            if not isinstance(c.func, ast.Name) or c.func.id not in _FUNCS or c.keywords:
                raise ExprError("허용하지 않는 함수 호출(허용: " + ", ".join(_FUNCS) + ")")
        elif isinstance(c, (ast.operator, ast.cmpop)):
            continue
        elif not isinstance(c, ok):
            raise ExprError(f"허용하지 않는 문법: {type(c).__name__}")


def evaluate(src_or_node, env: dict):
    node = parse(src_or_node) if isinstance(src_or_node, str) else src_or_node
    return _ev(node, env)


def _ev(n, env):
    if isinstance(n, ast.Constant):
        return n.value
    if isinstance(n, ast.Name):
        if n.id not in env:
            raise ExprError(f"알 수 없는 이름: {n.id}")
        return env[n.id]
    if isinstance(n, (ast.Tuple, ast.List)):
        return [_ev(e, env) for e in n.elts]
    if isinstance(n, ast.UnaryOp):
        v = _ev(n.operand, env)
        return (not v) if isinstance(n.op, ast.Not) else (-v if isinstance(n.op, ast.USub) else +v)
    if isinstance(n, ast.BinOp):
        a, b = _ev(n.left, env), _ev(n.right, env)
        if isinstance(a, (str, list)) or isinstance(b, (str, list)):
            if not (isinstance(n.op, ast.Add) and type(a) is type(b)):
                raise ExprError("문자열·리스트에는 같은 종류끼리의 + 만 허용한다")
        try:
            r = _BIN[type(n.op)](a, b)
        except ZeroDivisionError:
            raise ExprError("0으로 나눔") from None
        if isinstance(r, (str, list)) and len(r) > MAX_SEQ:
            raise ExprError("결과가 너무 크다")
        return r
    if isinstance(n, ast.BoolOp):
        if isinstance(n.op, ast.And):
            r = True
            for v in n.values:
                r = _ev(v, env)
                if not r:
                    return r
            return r
        r = False
        for v in n.values:
            r = _ev(v, env)
            if r:
                return r
        return r
    if isinstance(n, ast.Compare):
        left = _ev(n.left, env)
        for op, comp in zip(n.ops, n.comparators):
            right = _ev(comp, env)
            try:
                if not _CMP[type(op)](left, right):
                    return False
            except TypeError:
                raise ExprError("비교할 수 없는 타입") from None
            left = right
        return True
    if isinstance(n, ast.IfExp):
        return _ev(n.body, env) if _ev(n.test, env) else _ev(n.orelse, env)
    if isinstance(n, ast.Call):
        args = [_ev(a, env) for a in n.args]
        try:
            return _FUNCS[n.func.id](*args)
        except (TypeError, ValueError) as e:
            raise ExprError(f"{n.func.id} 호출 실패: {e}") from None
    raise ExprError(f"허용하지 않는 문법: {type(n).__name__}")
