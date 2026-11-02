"""오라클(정답을 만드는 쪽) 인터페이스, 내장 식 오라클, 자동 검증.

인터페이스(어떤 종류든 같다): 입력 목록 -> 출력 목록. 입력은 컬럼 이름 -> 값 dict, 출력은 JSON 으로 표현 가능한 값.
이 모듈은 **사용자 코드를 실행하지 않는다.** python/cmd 오라클은 oracle_exec.py 에만 있고, 그 모듈은 CLI 에서만 가져온다
(서버·Job 경로가 가져오지 않는다는 것을 tests/gen/test_no_server_exec.py 가 검사한다).

자동 검증이 보장하는 것과 못 하는 것: 알려진 정답(known) 일치, 독립 구현(oracle_alt) 일치, 성질식(properties) 성립,
출력이 닫힌 집합(labels) 안에 있는지. 두 구현이 같은 오해를 공유하면 통과하므로 **현실성이나 올바른 정의는 보장하지 않는다.**"""
from __future__ import annotations

import json

from . import expr
from .spec import Spec


class OracleError(RuntimeError):
    pass


class ExprOracle:
    """식 하나로 정답을 계산한다. 예: `'big' if n > 100 else 'small'`."""
    kind = "expr"

    def __init__(self, src: str):
        self.src = src
        self.node = expr.parse(src)

    def batch(self, inputs: list[dict]) -> list:
        try:
            return [expr.evaluate(self.node, dict(i)) for i in inputs]
        except expr.ExprError as e:
            raise OracleError(f"식 오라클 계산 실패: {e}") from None


def make_oracle(cfg: dict | None, allow_exec: bool = False):
    if not cfg:
        raise OracleError("오라클이 정의되지 않았다(spec.oracle)")
    kind = cfg.get("kind")
    if kind == "expr":
        return ExprOracle(cfg.get("expr", ""))
    if kind in ("python", "cmd"):
        if not allow_exec:
            raise OracleError(f"{kind} 오라클은 사용자 CI 러너에서 --allow-exec 로만 실행한다")
        from . import oracle_exec          # 의도적으로 지연 import: 서버 경로가 이 모듈을 가져오지 않게 한다
        return oracle_exec.make(cfg)
    raise OracleError(f"알 수 없는 오라클 종류: {kind!r}")


def to_label(out) -> str:
    """출력을 비교·라벨용 문자열로 바꾼다. 문자열은 그대로, 불리언은 true/false, 숫자는 str, 목록·객체는 정렬된 JSON."""
    if isinstance(out, str):
        return out
    if isinstance(out, bool):
        return "true" if out else "false"
    if isinstance(out, (int, float)) or out is None:
        return json.dumps(out)
    return json.dumps(out, ensure_ascii=False, sort_keys=True)


def verify(spec: Spec, inputs: list[dict], outputs: list, alt_outputs: list | None, known_outputs: list | None) -> dict:
    """자동 검증 결과. ok 가 False 이면 build 는 케이스 파일을 쓰지 않는다."""
    fails: list[dict] = []

    def add(kind, detail, index=None):
        if len(fails) < 50:
            fails.append({"check": kind, "index": index, "detail": detail})

    if len(outputs) != len(inputs):
        add("length", f"입력 {len(inputs)}개인데 출력 {len(outputs)}개")
        return {"ok": False, "checked": {}, "failures": fails}
    checked = {"cases": len(inputs), "known": 0, "alt": 0, "properties": 0, "labels": 0}
    for k, (kin, kexp, kout) in enumerate(zip([x["input"] for x in spec.known], [x["expected"] for x in spec.known],
                                              known_outputs or [])):
        checked["known"] += 1
        if to_label(kout) != to_label(kexp):
            add("known", f"known[{k}] 입력 {kin} 기대 {kexp!r} 인데 오라클 {kout!r}")
    if alt_outputs is not None:
        for i, (a, b) in enumerate(zip(outputs, alt_outputs)):
            checked["alt"] += 1
            if to_label(a) != to_label(b):
                add("alt", f"두 구현이 다르다: {a!r} vs {b!r} (입력 {inputs[i]})", i)
    for p in spec.properties:
        node = expr.parse(p)
        for i, (inp, out) in enumerate(zip(inputs, outputs)):
            checked["properties"] += 1
            try:
                ok = bool(expr.evaluate(node, {**inp, "output": out}))
            except expr.ExprError as e:
                ok, p_err = False, str(e)
                add("property", f"{p!r} 계산 오류: {p_err}", i)
                break
            if not ok:
                add("property", f"{p!r} 불성립: 입력 {inp} 출력 {out!r}", i)
                break
    if spec.labels is not None:
        allowed = set(spec.labels)
        for i, out in enumerate(outputs):
            checked["labels"] += 1
            if to_label(out) not in allowed:
                add("labels", f"출력 {out!r} 가 닫힌 집합 밖이다", i)
                break
    return {"ok": not fails, "checked": checked, "failures": fails}
