"""#169: GET /v1/projects/{slug}/decisions/stats."""
from .conftest import hdr
from .test_api import make_dataset, run_with_result


def test_stats_count_not_ready_reasons_and_respect_project_boundary(api, project):
    ds = make_dataset(api)
    base = run_with_result(api, ds, "base.json", "base")
    head = run_with_result(api, ds, "head.json", "head")
    cid = api.post("/v1/projects/p1/comparisons", json={"base_run_id": base, "head_run_id": head}, headers=hdr("alice")).json()["id"]
    pid = api.post("/v1/projects/p1/policies", json={"spec": {"version": 1, "name": "p", "rules": [{"metric": "correctness", "max_drop_pp": 3.0}]}},
                   headers=hdr("alice")).json()["id"]
    assert api.post(f"/v1/projects/p1/comparisons/{cid}/decision", json={"policy_id": pid}, headers=hdr("alice")).status_code == 201
    s = api.get("/v1/projects/p1/decisions/stats", headers=hdr("bob")).json()
    assert s["n"] == 1 and s["decisions"]["not_ready"] == 1 and s["blocked_ratio"] == 1.0
    assert "approval.dataset" in s["reasons"]["not_ready"] or "approval.thresholds" in s["reasons"]["not_ready"]
    assert api.get("/v1/projects/p1/decisions/stats?since=2999-01-01", headers=hdr("bob")).json()["n"] == 0
    assert api.get("/v1/projects/p1/decisions/stats?since=bad", headers=hdr("bob")).status_code == 422
    assert api.get("/v1/projects/p1/decisions/stats", headers=hdr("dave")).status_code == 403


def _decision(api, decision_policy_ok=True):
    ds = make_dataset(api)
    base = run_with_result(api, ds, "base.json", "base")
    head = run_with_result(api, ds, "head.json", "head")
    cid = api.post("/v1/projects/p1/comparisons", json={"base_run_id": base, "head_run_id": head}, headers=hdr("alice")).json()["id"]
    pid = api.post("/v1/projects/p1/policies", json={"spec": {"version": 1, "name": "p", "rules": [{"metric": "correctness", "max_drop_pp": 3.0}]}},
                   headers=hdr("alice")).json()["id"]
    return api.post(f"/v1/projects/p1/comparisons/{cid}/decision", json={"policy_id": pid}, headers=hdr("alice")).json()


def test_outcome_marking_rules_audit_and_rates(api, project):
    d = _decision(api)                                       # not_ready (unapproved)
    url = f"/v1/projects/p1/decisions/{d['id']}/outcome"
    assert api.post(url, json={"outcome": "false_positive", "note": "변경은 문서뿐"}, headers=hdr("alice")).status_code == 403   # evaluator 불가
    assert api.post(url, json={"outcome": "false_negative", "note": "막은 결정에 미탐은 없다"}, headers=hdr("carol")).status_code == 422
    r = api.post(url, json={"outcome": "false_positive", "note": "변경은 문서뿐"}, headers=hdr("carol"))
    assert r.status_code == 200 and r.json()["outcome"] == "false_positive" and r.json()["decision"] == "not_ready"   # 결정은 그대로
    s = api.get("/v1/projects/p1/decisions/stats", headers=hdr("bob")).json()
    assert s["outcomes"]["false_positive"] == 1 and s["marked"] == 1 and s["false_positive_rate"] == 1.0 and s["false_negative_rate"] is None
    audit = api.get("/v1/projects/p1/audit", headers=hdr("carol")).json()
    assert any(a["action"] == "decision.outcome" and a["detail"]["new"] == "false_positive" for a in audit)
