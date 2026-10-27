"""ScoreConfig CRUD API (#55 모델 위 — 지금까지 API 가 없었다).

생성은 approver(점수 계약), 조회는 viewer, 보관은 approver. 타입별 필드 검증과 프로젝트 경계를 본다.
"""
from __future__ import annotations

from .conftest import hdr


def test_create_requires_approver(api, project):
    body = {"name": "quality", "data_type": "boolean"}
    assert api.post("/v1/projects/p1/score-configs", json=body, headers=hdr("bob")).status_code == 403     # viewer
    assert api.post("/v1/projects/p1/score-configs", json=body, headers=hdr("alice")).status_code == 403   # evaluator
    r = api.post("/v1/projects/p1/score-configs", json=body, headers=hdr("carol"))                          # approver
    assert r.status_code == 201, r.text
    assert r.json()["data_type"] == "boolean" and r.json()["is_archived"] is False


def test_numeric_range_validated(api, project):
    bad = {"name": "n", "data_type": "numeric", "min_value": 1.0, "max_value": 0.0}
    assert api.post("/v1/projects/p1/score-configs", json=bad, headers=hdr("carol")).status_code == 422
    ok = {"name": "n", "data_type": "numeric", "min_value": 0.0, "max_value": 1.0}
    assert api.post("/v1/projects/p1/score-configs", json=ok, headers=hdr("carol")).status_code == 201


def test_categorical_requires_categories(api, project):
    assert api.post("/v1/projects/p1/score-configs", json={"name": "c", "data_type": "categorical"},
                    headers=hdr("carol")).status_code == 422
    # 잘못된 모양(label/value 누락)은 pydantic 422
    assert api.post("/v1/projects/p1/score-configs",
                    json={"name": "c", "data_type": "categorical", "categories": [{"label": "x"}]},
                    headers=hdr("carol")).status_code == 422
    r = api.post("/v1/projects/p1/score-configs",
                 json={"name": "c", "data_type": "categorical",
                       "categories": [{"label": "Good", "value": "good"}, {"label": "Bad", "value": "bad"}]},
                 headers=hdr("carol"))
    assert r.status_code == 201, r.text


def test_categorical_rejects_duplicate_values(api, project):
    body = {"name": "c", "data_type": "categorical",
            "categories": [{"label": "A", "value": "x"}, {"label": "B", "value": "x"}]}
    assert api.post("/v1/projects/p1/score-configs", json=body, headers=hdr("carol")).status_code == 422


def test_duplicate_name_rejected(api, project):
    body = {"name": "dup", "data_type": "boolean"}
    assert api.post("/v1/projects/p1/score-configs", json=body, headers=hdr("carol")).status_code == 201
    assert api.post("/v1/projects/p1/score-configs", json=body, headers=hdr("carol")).status_code == 409


def test_list_hides_archived_by_default(api, project):
    cid = api.post("/v1/projects/p1/score-configs", json={"name": "q", "data_type": "boolean"}, headers=hdr("carol")).json()["id"]
    assert api.post(f"/v1/projects/p1/score-configs/{cid}/archive", headers=hdr("carol")).status_code == 200
    assert [c["id"] for c in api.get("/v1/projects/p1/score-configs", headers=hdr("bob")).json()] == []
    archived = api.get("/v1/projects/p1/score-configs?include_archived=true", headers=hdr("bob")).json()
    assert [c["id"] for c in archived] == [cid] and archived[0]["is_archived"] is True


def test_not_visible_across_projects(api, project):
    cid = api.post("/v1/projects/p1/score-configs", json={"name": "q", "data_type": "boolean"}, headers=hdr("carol")).json()["id"]
    assert api.post("/v1/projects", json={"slug": "p2", "name": "P2"}, headers=hdr("admin")).status_code == 201
    api.post("/v1/projects/p2/members", json={"subject": "carol", "role": "approver"}, headers=hdr("admin"))
    # p2 경로로 p1 척도 보관 시도 → 404
    assert api.post(f"/v1/projects/p2/score-configs/{cid}/archive", headers=hdr("carol")).status_code == 404
    assert [c["id"] for c in api.get("/v1/projects/p2/score-configs", headers=hdr("carol")).json()] == []
