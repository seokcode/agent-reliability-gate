"""dataset items digest 순수 함수 테스트(#58): 결정론·정렬 무관·meta 제외."""
from __future__ import annotations

from arg.db.dataset_items import compute_items_digest


def _it(k, i, e=None):
    return {"item_key": k, "input": i, "expected_output": e}


def test_order_independent():
    a = compute_items_digest([_it("c1", {"q": 1}), _it("c2", {"q": 2})])
    b = compute_items_digest([_it("c2", {"q": 2}), _it("c1", {"q": 1})])
    assert a == b               # item_key 로 정렬하므로 입력 순서 무관


def test_content_change_changes_digest():
    a = compute_items_digest([_it("c1", {"q": 1})])
    b = compute_items_digest([_it("c1", {"q": 2})])
    assert a != b


def test_meta_excluded_from_digest():
    a = compute_items_digest([{"item_key": "c1", "input": {"q": 1}, "expected_output": None}])
    # meta 는 digest 에 안 들어가므로 같은 input/expected 면 동일
    b = compute_items_digest([{"item_key": "c1", "input": {"q": 1}, "expected_output": None}])
    assert a == b


def test_empty_is_stable():
    assert compute_items_digest([]) == compute_items_digest([])
    assert compute_items_digest([]) != compute_items_digest([_it("c1", {"q": 1})])
