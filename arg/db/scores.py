"""점수 입력 검증(#55). `ScoreConfig` 가 규정한 척도에 값이 맞는지 순수 함수로 강제한다.

서버(검토 점수 기록 API)가 이 함수로 입력을 검증한다. 입력을 변형하지 않는다(immutable).
설계 참고(스키마만, 런타임 의존 없음): 관측 도구의 score 유형(NUMERIC/CATEGORICAL/BOOLEAN) 패턴.
"""
from __future__ import annotations

from typing import Any

from .models import ScoreConfig, ScoreDataType

_TRUE = {True, 1, "true", "1"}
_FALSE = {False, 0, "false", "0"}


def _as_finite_number(value: Any) -> float:
    # bool 은 int 의 서브클래스라 숫자 점수로 받지 않는다(불리언 척도는 boolean 타입으로).
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"숫자 점수를 기대했으나 {value!r} 를 받음")
    try:
        number = float(value)
    except ValueError:
        raise ValueError(f"숫자 점수를 기대했으나 {value!r} 를 받음") from None
    if number != number or number in (float("inf"), float("-inf")):
        raise ValueError(f"유한한 숫자를 기대했으나 {value!r} 를 받음")
    return number


def validate_score(config: ScoreConfig, value: Any) -> None:
    """`value` 가 `config` 를 만족하지 않으면 ValueError. 입력을 변형하지 않는다."""
    if config.is_archived:
        raise ValueError(f"점수 설정 {config.name!r} 은 보관됨(archived)이라 새 점수를 받을 수 없음")

    if config.data_type is ScoreDataType.numeric:
        number = _as_finite_number(value)
        lo, hi = config.min_value, config.max_value
        if lo is not None and number < float(lo):
            raise ValueError(f"{number} 는 최소 {lo} 보다 작음")
        if hi is not None and number > float(hi):
            raise ValueError(f"{number} 는 최대 {hi} 보다 큼")

    elif config.data_type is ScoreDataType.categorical:
        allowed = {c["value"] for c in (config.categories or []) if isinstance(c, dict) and "value" in c}
        if not allowed:
            raise ValueError(f"점수 설정 {config.name!r} 에 정의된 범주(categories)가 없음")
        try:
            ok = value in allowed
        except TypeError:   # 해시 불가 입력
            ok = False
        if not ok:
            raise ValueError(f"{value!r} 는 허용 범주 {sorted(allowed, key=str)} 중 하나가 아님")

    elif config.data_type is ScoreDataType.boolean:
        try:
            ok = value in _TRUE or value in _FALSE
        except TypeError:
            ok = False
        if not ok:
            raise ValueError(f"0/1 또는 true/false 를 기대했으나 {value!r} 를 받음")

    else:   # pragma: no cover - enum 확장 시 방어
        raise ValueError(f"지원하지 않는 점수 타입 {config.data_type!r}")
