"""프롬프트 레지스트리 API (#57): 버전(불변)·라벨(production/staging).

생성·staging 라벨은 evaluator, production 라벨 이동은 approver + 사유. (project,name,label) 유니크로 production 은 하나만.
설계 참고(스키마만): 관측·게이트웨이 계열 도구의 프롬프트 레지스트리. sqlite + (가능하면) PostgreSQL 양쪽에서 돈다.
"""
from __future__ import annotations

from .conftest import hdr


def _mk(api, name="greet", body="You are helpful.", token="alice"):
    return api.post("/v1/projects/p1/prompts", json={"name": name, "body": body, "config": {"model": "solar-mini4"}},
                    headers=hdr(token))


def test_create_version_autoincrements(api, project):
    r1 = _mk(api); r2 = _mk(api)
    assert r1.status_code == 201 and r2.status_code == 201, (r1.text, r2.text)
    assert r1.json()["version"] == 1 and r2.json()["version"] == 2
    assert r2.json()["name"] == "greet" and r2.json()["config"] == {"model": "solar-mini4"}


def test_create_requires_evaluator(api, project):
    # viewer(bob) 불가, evaluator(alice) 가능
    assert _mk(api, token="bob").status_code == 403
    assert _mk(api, token="alice").status_code == 201


def test_body_length_capped(api, project):
    big = "x" * 70000
    assert api.post("/v1/projects/p1/prompts", json={"name": "big", "body": big}, headers=hdr("alice")).status_code == 422


def test_list_shows_versions_newest_first_with_labels(api, project):
    p1 = _mk(api).json(); p2 = _mk(api).json()
    # staging 라벨을 v1 에 (evaluator 가능)
    assert api.put("/v1/projects/p1/prompts/greet/labels",
                   json={"label": "staging", "prompt_id": p1["id"]}, headers=hdr("alice")).status_code == 200
    rows = api.get("/v1/projects/p1/prompts", headers=hdr("bob")).json()
    greet = [r for r in rows if r["name"] == "greet"]
    assert [r["version"] for r in greet] == [2, 1]          # 최신 버전 우선
    v1 = next(r for r in greet if r["version"] == 1)
    assert v1["labels"] == ["staging"]


def test_production_label_requires_approver_and_evidence(api, project):
    p = _mk(api).json()
    # evaluator 는 production 불가
    assert api.put("/v1/projects/p1/prompts/greet/labels",
                   json={"label": "production", "prompt_id": p["id"], "evidence": "배포"}, headers=hdr("alice")).status_code == 403
    # approver 라도 사유 없으면 422
    assert api.put("/v1/projects/p1/prompts/greet/labels",
                   json={"label": "production", "prompt_id": p["id"]}, headers=hdr("carol")).status_code == 422
    # approver + 사유 → 200
    r = api.put("/v1/projects/p1/prompts/greet/labels",
                json={"label": "production", "prompt_id": p["id"], "evidence": "v1 배포 승인"}, headers=hdr("carol"))
    assert r.status_code == 200 and r.json()["label"] == "production"


def test_production_label_moves_and_stays_unique(api, project):
    p1 = _mk(api).json(); p2 = _mk(api).json()
    api.put("/v1/projects/p1/prompts/greet/labels",
            json={"label": "production", "prompt_id": p1["id"], "evidence": "v1"}, headers=hdr("carol"))
    # v2 로 이동
    api.put("/v1/projects/p1/prompts/greet/labels",
            json={"label": "production", "prompt_id": p2["id"], "evidence": "v2 승격"}, headers=hdr("carol"))
    labels = api.get("/v1/projects/p1/prompts/greet/labels", headers=hdr("bob")).json()
    # production 은 하나만, v2 를 가리킨다. latest 도 v2.
    assert labels["labels"]["production"] == p2["id"]
    assert labels["latest_version"] == 2 and labels["latest_id"] == p2["id"]


def test_label_rejects_foreign_prompt(api, project):
    _mk(api)
    assert api.post("/v1/projects", json={"slug": "p2", "name": "P2"}, headers=hdr("admin")).status_code == 201
    api.post("/v1/projects/p2/members", json={"subject": "alice", "role": "evaluator"}, headers=hdr("admin"))
    other = api.post("/v1/projects/p2/prompts", json={"name": "greet", "body": "x"}, headers=hdr("alice")).json()
    # p1 의 greet 라벨에 p2 의 prompt_id → 404
    assert api.put("/v1/projects/p1/prompts/greet/labels",
                   json={"label": "staging", "prompt_id": other["id"]}, headers=hdr("alice")).status_code == 404


def test_prompts_not_visible_across_projects(api, project):
    _mk(api)
    assert api.post("/v1/projects", json={"slug": "p2", "name": "P2"}, headers=hdr("admin")).status_code == 201
    api.post("/v1/projects/p2/members", json={"subject": "bob", "role": "viewer"}, headers=hdr("admin"))
    assert api.get("/v1/projects/p2/prompts", headers=hdr("bob")).json() == []
