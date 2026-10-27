"""데이터셋 아이템 버전관리 API (#58): 소프트 버전·items_digest·승인 우회 방지.

- upsert 는 append-only(기존 유효 행 valid_to 찍고 새 행). 현재 유효는 (dataset_id,item_key) 당 1건.
- 삭제는 valid_to 만 찍는다(이력 보존). items_digest·n_cases 는 현재 유효 집합에서 재계산.
- 승인 후 데이터가 바뀌면 approved_valid=False(재승인 필요, 변경 데이터 승인 우회 방지).
sqlite + (가능하면) PostgreSQL 양쪽에서 돈다.
"""
from __future__ import annotations

from .conftest import hdr


def _ds(api, name="ds1", version="v1"):
    r = api.post("/v1/projects/p1/datasets",
                 json={"name": name, "version": version, "digest": "deadbeef", "n_cases": 1}, headers=hdr("alice"))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _put(api, did, key, inp, token="alice", expected=None, meta=None):
    body = {"item_key": key, "input": inp}
    if expected is not None:
        body["expected_output"] = expected
    if meta is not None:
        body["meta"] = meta
    return api.put(f"/v1/projects/p1/datasets/{did}/items/{key}", json=body, headers=hdr(token))


def test_upsert_requires_evaluator(api, project):
    did = _ds(api)
    assert _put(api, did, "c1", {"q": "a"}, token="bob").status_code == 403   # viewer 불가
    assert _put(api, did, "c1", {"q": "a"}, token="alice").status_code == 200


def test_items_digest_changes_with_content_and_is_deterministic(api, project):
    did = _ds(api)
    d1 = _put(api, did, "c1", {"q": "a"}).json()["items_digest"]
    d2 = _put(api, did, "c2", {"q": "b"}).json()["items_digest"]
    assert d1 and d2 and d1 != d2            # 아이템 추가로 지문 변화
    # 같은 내용 재적용 → 지문 동일(결정론)
    api.delete(f"/v1/projects/p1/datasets/{did}/items/c2", headers=hdr("alice"))
    d3 = api.get(f"/v1/projects/p1/datasets/{did}/items", headers=hdr("bob")).json()["items_digest"]
    assert d3 == d1                          # c2 삭제 후 c1만 → 최초 지문과 동일


def test_upsert_is_append_only_current_is_one(api, project):
    did = _ds(api)
    _put(api, did, "c1", {"q": "a"})
    _put(api, did, "c1", {"q": "A"})         # 같은 key 수정 → 기존 닫고 새 행
    items = api.get(f"/v1/projects/p1/datasets/{did}/items", headers=hdr("bob")).json()["items"]
    cur = [i for i in items if i["item_key"] == "c1"]
    assert len(cur) == 1 and cur[0]["input"] == {"q": "A"}   # 현재 유효는 1건, 최신 내용


def test_delete_is_soft_and_updates_count(api, project):
    did = _ds(api)
    _put(api, did, "c1", {"q": "a"}); _put(api, did, "c2", {"q": "b"})
    r = api.delete(f"/v1/projects/p1/datasets/{did}/items/c1", headers=hdr("alice"))
    assert r.status_code == 200 and r.json()["n_cases"] == 1
    assert api.delete(f"/v1/projects/p1/datasets/{did}/items/c1", headers=hdr("alice")).status_code == 404  # 이미 없음


def test_oversized_item_rejected(api, project):
    did = _ds(api)
    big = {"q": "x" * 70000}
    assert _put(api, did, "big", big).status_code == 422


def test_item_key_path_body_mismatch(api, project):
    did = _ds(api)
    r = api.put(f"/v1/projects/p1/datasets/{did}/items/c1",
                json={"item_key": "c2", "input": {"q": "a"}}, headers=hdr("alice"))
    assert r.status_code == 422


def test_approval_invalidated_when_items_change(api, project):
    did = _ds(api)
    _put(api, did, "c1", {"q": "a"})
    # approver 가 승인 → approved_valid True
    assert api.post(f"/v1/projects/p1/datasets/{did}/approve",
                    json={"evidence": "검토 완료"}, headers=hdr("carol")).status_code == 200
    d = next(x for x in api.get("/v1/projects/p1/datasets", headers=hdr("bob")).json() if x["id"] == did)
    assert d["approved"] is True and d["approved_valid"] is True
    # 데이터가 바뀌면 승인은 남아 있되 approved_valid=False(재승인 필요)
    _put(api, did, "c1", {"q": "CHANGED"})
    d2 = next(x for x in api.get("/v1/projects/p1/datasets", headers=hdr("bob")).json() if x["id"] == did)
    assert d2["approved"] is True and d2["approved_valid"] is False
