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
