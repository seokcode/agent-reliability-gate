"""영속 사람 검토 큐 + 아이템 (#56).

큐 생성(approver) → run 후보로 populate → claim(원자적 락) → complete(점수 검증) 흐름과
권한 경계·동시성·프로젝트 경계를 behavior 수준에서 본다. sqlite 와 (가능하면) PostgreSQL 양쪽에서 돈다.
"""
from __future__ import annotations

import uuid

from sqlalchemy.orm import Session as OrmSession

from arg.db.models import ScoreConfig, ScoreDataType

from .conftest import hdr, load
from .test_api import make_dataset, run_with_result


def _populated_queue(api, engine, score_config_ids=None):
    """p1 에 run(base.json 결과) 을 만들고, 큐를 생성해 그 run 으로 채운 뒤 (queue_id, run_id, items) 를 돌려준다."""
    ds = make_dataset(api)
    rid = run_with_result(api, ds, "base.json", "base")
    body = {"name": "q1", "score_config_ids": score_config_ids or []}
    q = api.post("/v1/projects/p1/queues", json=body, headers=hdr("carol"))   # approver
    assert q.status_code == 201, q.text
    qid = q.json()["id"]
    pop = api.post(f"/v1/projects/p1/queues/{qid}/populate", json={"run_id": rid}, headers=hdr("carol"))
    assert pop.status_code == 200, pop.text
    items = api.get(f"/v1/projects/p1/queues/{qid}/items", headers=hdr("bob")).json()
    return qid, rid, items


# ----------------------------------------------------------------------------- 생성·권한

def test_create_queue_requires_approver(api, project):
    assert api.post("/v1/projects/p1/queues", json={"name": "q"}, headers=hdr("bob")).status_code == 403      # viewer
    assert api.post("/v1/projects/p1/queues", json={"name": "q"}, headers=hdr("alice")).status_code == 403    # evaluator
    r = api.post("/v1/projects/p1/queues", json={"name": "q"}, headers=hdr("carol"))                          # approver
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "q" and r.json()["score_config_ids"] == []


def test_duplicate_queue_name_rejected(api, project):
    assert api.post("/v1/projects/p1/queues", json={"name": "dup"}, headers=hdr("carol")).status_code == 201
    assert api.post("/v1/projects/p1/queues", json={"name": "dup"}, headers=hdr("carol")).status_code == 409


def test_create_queue_rejects_foreign_score_config(api, project):
    """존재하지 않는(또는 타 프로젝트) score_config id 는 404 로 막는다(신뢰 경계)."""
    bogus = str(uuid.uuid4())
    r = api.post("/v1/projects/p1/queues", json={"name": "q", "score_config_ids": [bogus]}, headers=hdr("carol"))
    assert r.status_code == 404


# ----------------------------------------------------------------------------- populate

def test_populate_fills_items_and_is_idempotent(api, project, engine):
    qid, rid, items = _populated_queue(api, engine)
    assert items, "후보가 하나 이상 큐에 들어가야 한다"
    assert all(it["status"] == "pending" for it in items)
    before = len(items)
    # 같은 run 으로 다시 채워도 중복이 생기지 않는다
    again = api.post(f"/v1/projects/p1/queues/{qid}/populate", json={"run_id": rid}, headers=hdr("carol"))
    assert again.status_code == 200
    assert again.json()["added"] == 0 and again.json()["skipped"] == before
    after = api.get(f"/v1/projects/p1/queues/{qid}/items", headers=hdr("bob")).json()
    assert len(after) == before


def test_populate_requires_result(api, project):
    ds = make_dataset(api)
    r = api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "ref": "base", "model": "m", "prompt_id": "x", "repeats": 1}, headers=hdr("alice"))
    rid = r.json()["id"]
    q = api.post("/v1/projects/p1/queues", json={"name": "q"}, headers=hdr("carol")).json()["id"]
    assert api.post(f"/v1/projects/p1/queues/{q}/populate", json={"run_id": rid}, headers=hdr("carol")).status_code == 409


def test_populate_rejects_run_from_other_project(api, project):
    """다른 프로젝트의 run 을 끌어오지 못한다."""
    ds = make_dataset(api)
    rid = run_with_result(api, ds, "base.json", "base")
    assert api.post("/v1/projects", json={"slug": "p2", "name": "P2"}, headers=hdr("admin")).status_code == 201
    api.post("/v1/projects/p2/members", json={"subject": "carol", "role": "approver"}, headers=hdr("admin"))
    q2 = api.post("/v1/projects/p2/queues", json={"name": "q"}, headers=hdr("carol")).json()["id"]
    # p2 큐에 p1 의 run → 404(그 프로젝트에 없는 실행)
    assert api.post(f"/v1/projects/p2/queues/{q2}/populate", json={"run_id": rid}, headers=hdr("carol")).status_code == 404


# ----------------------------------------------------------------------------- claim(락)

def test_claim_locks_and_blocks_others(api, project, engine):
    qid, _, items = _populated_queue(api, engine)
    iid = items[0]["id"]
    first = api.post(f"/v1/projects/p1/queues/{qid}/items/{iid}/claim", headers=hdr("alice"))
    assert first.status_code == 200, first.text
    assert first.json()["locked_by"] == "alice" and first.json()["in_progress"] is True
    # 같은 사람은 재-claim 가능(멱등), 남은 409
    assert api.post(f"/v1/projects/p1/queues/{qid}/items/{iid}/claim", headers=hdr("alice")).status_code == 200
    # carol 은 approver 이지만 evaluator 권한도 포함(상위 역할). 다른 evaluator 가 없으므로 admin 으로 경쟁 확인.
    blocked = api.post(f"/v1/projects/p1/queues/{qid}/items/{iid}/claim", headers=hdr("admin"))
    assert blocked.status_code == 409


def test_claim_requires_evaluator(api, project, engine):
    qid, _, items = _populated_queue(api, engine)
    iid = items[0]["id"]
    assert api.post(f"/v1/projects/p1/queues/{qid}/items/{iid}/claim", headers=hdr("bob")).status_code == 403   # viewer


# ----------------------------------------------------------------------------- complete(점수 검증)

def test_complete_without_config_takes_unit_score(api, project, engine):
    qid, _, items = _populated_queue(api, engine)
    iid = items[0]["id"]
    api.post(f"/v1/projects/p1/queues/{qid}/items/{iid}/claim", headers=hdr("alice"))
    # 범위 밖 점수는 422
    assert api.post(f"/v1/projects/p1/queues/{qid}/items/{iid}/complete", json={"score_value": 1.5}, headers=hdr("alice")).status_code == 422
    r = api.post(f"/v1/projects/p1/queues/{qid}/items/{iid}/complete", json={"score_value": 1.0, "note": "ok"}, headers=hdr("alice"))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "completed" and r.json()["score"] == 1.0 and r.json()["completed_by"] == "alice"
    # 두 번 완료 불가
    assert api.post(f"/v1/projects/p1/queues/{qid}/items/{iid}/complete", json={"score_value": 0.0}, headers=hdr("alice")).status_code == 409


def test_complete_blocked_for_non_locker(api, project, engine):
    qid, _, items = _populated_queue(api, engine)
    iid = items[0]["id"]
    api.post(f"/v1/projects/p1/queues/{qid}/items/{iid}/claim", headers=hdr("alice"))
    # admin 이 남의 락을 덮어쓰고 완료하지 못한다
    assert api.post(f"/v1/projects/p1/queues/{qid}/items/{iid}/complete", json={"score_value": 1.0}, headers=hdr("admin")).status_code == 409


def test_complete_validates_against_queue_score_config(api, project, engine):
    """큐에 categorical ScoreConfig 를 붙이면 완료 시 그 척도로 점수를 검증한다."""
    # ScoreConfig 는 아직 API 가 없어 DB 에 직접 넣는다(#55 모델만 있음).
    r = api.post("/v1/projects/p1/datasets", json={"name": "d", "version": "1", "digest": "abcd", "n_cases": 1}, headers=hdr("alice"))
    pid = None
    with OrmSession(engine) as s:
        from arg.db.models import Project
        pid = s.query(Project).filter_by(slug="p1").one().id
        cfg = ScoreConfig(project_id=pid, name="verdict", data_type=ScoreDataType.categorical,
                          categories=[{"label": "Good", "value": "good"}, {"label": "Bad", "value": "bad"}])
        s.add(cfg)
        s.commit()
        cfg_id = str(cfg.id)
    qid, _, items = _populated_queue(api, engine, score_config_ids=[cfg_id])
    iid = items[0]["id"]
    api.post(f"/v1/projects/p1/queues/{qid}/items/{iid}/claim", headers=hdr("alice"))
    # config_id 없이 완료하려 하면 422(큐가 점수 설정을 요구)
    assert api.post(f"/v1/projects/p1/queues/{qid}/items/{iid}/complete", json={"score_value": "good"}, headers=hdr("alice")).status_code == 422
    # 허용 범주 밖 → 422
    assert api.post(f"/v1/projects/p1/queues/{qid}/items/{iid}/complete",
                    json={"config_id": cfg_id, "score_value": "meh"}, headers=hdr("alice")).status_code == 422
    # 허용 범주 → 200
    ok = api.post(f"/v1/projects/p1/queues/{qid}/items/{iid}/complete",
                  json={"config_id": cfg_id, "score_value": "good"}, headers=hdr("alice"))
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "completed"


def test_complete_without_prior_claim_succeeds(api, project, engine):
    """락 없이 바로 완료할 수 있다(claim 은 경쟁 상황에서만 필요한 선택 단계)."""
    qid, _, items = _populated_queue(api, engine)
    iid = items[0]["id"]
    r = api.post(f"/v1/projects/p1/queues/{qid}/items/{iid}/complete", json={"score_value": 0.0}, headers=hdr("alice"))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "completed" and r.json()["completed_by"] == "alice"


# ----------------------------------------------------------------------------- 프로젝트 경계

def test_queue_not_visible_across_projects(api, project):
    qid = api.post("/v1/projects/p1/queues", json={"name": "q"}, headers=hdr("carol")).json()["id"]
    assert api.post("/v1/projects", json={"slug": "p2", "name": "P2"}, headers=hdr("admin")).status_code == 201
    api.post("/v1/projects/p2/members", json={"subject": "carol", "role": "approver"}, headers=hdr("admin"))
    # p2 경로로 p1 큐를 조회 → 404
    assert api.get(f"/v1/projects/p2/queues/{qid}/items", headers=hdr("carol")).status_code == 404
