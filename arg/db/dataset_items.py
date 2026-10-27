"""데이터셋 아이템 지문·유효 집합 계산(#58). 순수 함수 — DB 세션을 받지 않는다(호출부가 행을 넘긴다).

정규화 규칙(결정론적 digest): 현재 유효 아이템만, item_key 오름차순, input+expected_output 만 포함(meta 제외),
JSON sort_keys + 공백 제거. SHA-256 앞 16자(기존 cases_digest 형식과 통일).
"""
from __future__ import annotations

import hashlib
import json
from typing import Iterable


def item_payload(item_key: str, input_obj, expected_output) -> dict:
    """digest 에 들어가는 정규 페이로드. meta 는 지문에서 제외한다(내용 변화만 추적)."""
    return {"k": item_key, "i": input_obj, "e": expected_output}


def compute_items_digest(items: Iterable[dict]) -> str:
    """items: [{"item_key","input","expected_output"}, ...] (현재 유효분만 호출부가 걸러 전달).

    빈 집합이면 빈 문자열이 아니라 빈 목록 지문을 돌려준다(없음과 '0건'을 구분)."""
    norm = sorted(
        (item_payload(it["item_key"], it.get("input"), it.get("expected_output")) for it in items),
        key=lambda d: d["k"],
    )
    canon = json.dumps(norm, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]
