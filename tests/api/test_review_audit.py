"""API 사람 검토의 감사 기록(#336): 원인, 큐 진입·응답 시각, 최종 결론."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from arg import human_queue as hq
from arg.db.models import Project, ScoreConfig, ScoreDataType

from .conftest import hdr, load
from .test_api import make_dataset

QUEUED_AT = "2026-01-01T00:00:00+00:00"      # 과거 시각이어야 대기 시간이 음수가 되지 않는다


def _run_with_queued_case(api):
    """head.json 의 첫 케이스를 어댑터가 사람 검토 큐에 올린 상태로 업로드한다. (run_id, 큐에 올린 case_id, 안 올린 case_id)."""
    ds = make_dataset(api)
    doc = load("head.json")
    queued = doc["cases"][0]["case_id"]
    other = next(c["case_id"] for c in doc["cases"] if c["case_id"] != queued)
    for c in doc["cases"]:
        c.pop("human_review", None)
    doc["cases"][0]["human_review"] = {"status": "pending", "reason": "high-risk category", "route_reason": "high-risk category",
                                       "cause": "high_risk", "model_answer": "permission_denied", "model_score": 1.0,
                                       "queued_at": QUEUED_AT}
    rid = api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "ref": "head", "model": "solar-mini4", "prompt_id": "x", "repeats": 3},
                   headers=hdr("alice")).json()["id"]
    up = api.post(f"/v1/projects/p1/runs/{rid}/result", json={"status": "succeeded", "result": doc, "artifact_uri": "file:///tmp/x.json"},
                  headers=hdr("alice"))
    assert up.status_code == 200, up.text
    return rid, queued, other


def _review_audit(api, rid, case_id) -> dict:
    log = api.get("/v1/projects/p1/audit?limit=200", headers=hdr("carol")).json()
    return next(a for a in log if a["action"] == "review.score" and a["target_id"] == f"{rid}:{case_id}")["detail"]


def _complete(api, rid, case_id, body, score_config_ids=()):
    q = api.post("/v1/projects/p1/queues", json={"name": "q1", "score_config_ids": list(score_config_ids)}, headers=hdr("carol")).json()["id"]
    assert api.post(f"/v1/projects/p1/queues/{q}/populate", json={"run_id": rid, "top": 1.0}, headers=hdr("carol")).status_code == 200
    item = next(i for i in api.get(f"/v1/projects/p1/queues/{q}/items", headers=hdr("bob")).json() if i["case_id"] == case_id)
    api.post(f"/v1/projects/p1/queues/{q}/items/{item['id']}/claim", headers=hdr("alice"))
    r = api.post(f"/v1/projects/p1/queues/{q}/items/{item['id']}/complete", json=body, headers=hdr("alice"))
    assert r.status_code == 200, r.text
    return item


def _config(engine, **kw) -> str:
    with OrmSession(engine) as s:
        cfg = ScoreConfig(project_id=s.scalars(select(Project.id).where(Project.slug == "p1")).one(), name="v", **kw)
        s.add(cfg)
        s.commit()
        return str(cfg.id)


def test_direct_review_audit_has_cause_times_and_final_decision(api, project):
    rid, case_id, _ = _run_with_queued_case(api)
    assert api.post(f"/v1/projects/p1/runs/{rid}/review/{case_id}", json={"score": 0.0}, headers=hdr("alice")).status_code == 200
    d = _review_audit(api, rid, case_id)
    assert (d["cause"], d["queued_at"], d["model_score"], d["final_decision"]) == ("high_risk", QUEUED_AT, 1.0, "overturned")
    assert dt.datetime.fromisoformat(d["answered_at"]).tzinfo is not None
    # 감사 기록만으로 대기 시간 통계가 나온다
    assert hq.review_stats([d])["wait_seconds"]["n"] == 1


def test_direct_review_of_unqueued_case_does_not_invent_values(api, project):
    rid, _, other = _run_with_queued_case(api)
    assert api.post(f"/v1/projects/p1/runs/{rid}/review/{other}", json={"score": 1.0}, headers=hdr("alice")).status_code == 200
    d = _review_audit(api, rid, other)
    assert d["cause"] is None and d["queued_at"] is None and d["final_decision"] is None and d["answered_at"]


def test_queue_complete_audit_has_cause_times_and_final_decision(api, project):
    rid, case_id, _ = _run_with_queued_case(api)
    _complete(api, rid, case_id, {"score_value": 1.0})
    d = _review_audit(api, rid, case_id)
    assert (d["cause"], d["queued_at"], d["final_decision"]) == ("high_risk", QUEUED_AT, "upheld")
    assert d["answered_at"] and d["score_value"] == 1.0


def test_queue_complete_without_adapter_time_uses_queue_item_creation(api, project):
    rid, _, other = _run_with_queued_case(api)
    _complete(api, rid, other, {"score_value": 1.0})
    d = _review_audit(api, rid, other)
    wait = hq.review_stats([d])["wait_seconds"]
    assert d["cause"] is None and wait["n"] == 1 and 0 <= wait["median"] < 60


def test_queue_complete_boolean_config_decides(api, project, engine):
    rid, case_id, _ = _run_with_queued_case(api)
    cfg = _config(engine, data_type=ScoreDataType.boolean)
    _complete(api, rid, case_id, {"config_id": cfg, "score_value": "false"}, [cfg])
    assert _review_audit(api, rid, case_id)["final_decision"] == "overturned"


def test_queue_complete_other_scale_leaves_final_decision_empty(api, project, engine):
    """1~5 척도의 점수는 0/1 채점 점수와 비교할 수 없다."""
    rid, case_id, _ = _run_with_queued_case(api)
    cfg = _config(engine, data_type=ScoreDataType.numeric, min_value=1, max_value=5)
    _complete(api, rid, case_id, {"config_id": cfg, "score_value": 1}, [cfg])
    d = _review_audit(api, rid, case_id)
    assert d["final_decision"] is None and d["cause"] == "high_risk"
