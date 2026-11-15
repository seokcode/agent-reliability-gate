"""CI already ran the evaluation and only uploads the result: reserving a run must not start a cluster Job."""
from arg.api.settings import Settings

from .conftest import hdr, load
from .test_api import make_dataset


def reserve(api, ds, token="alice", **extra):
    r = api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "model": "m", "prompt_id": "p", "ref": "head", "execute": False, **extra},
                 headers=hdr(token))
    assert r.status_code == 202, r.text
    return r.json()


def test_external_run_does_not_call_the_executor_and_accepts_the_upload(api, project, executor):
    ds = make_dataset(api)
    run = reserve(api, ds)
    assert executor.submitted == [] and run["status"] == "running" and run["executor"] == "ci" and run["external"] is True and not run.get("job_name")
    doc = load("head.json")
    r = api.post(f"/v1/projects/p1/runs/{run['id']}/result", json={"status": "succeeded", "result": doc}, headers=hdr("alice"))
    assert r.status_code == 200 and r.json()["status"] == "succeeded"
    log = api.get("/v1/projects/p1/audit?limit=50", headers=hdr("carol")).json()
    sub = next(a for a in log if a["action"] == "run.submit")
    assert sub["detail"].get("external") is True


def test_external_run_is_not_failed_by_reconcile_but_still_times_out(api, project, executor):
    ds = make_dataset(api)
    run = reserve(api, ds)
    executor.state = "failed"                                    # there is no job: the executor's state must not matter
    assert api.get(f"/v1/projects/p1/runs/{run['id']}", headers=hdr("bob")).json()["status"] == "running"
    api.app.state.settings = Settings(run_timeout_seconds=0)     # CI never uploaded
    after = api.get(f"/v1/projects/p1/runs/{run['id']}", headers=hdr("bob")).json()
    assert after["status"] == "timed_out" and executor.cancelled == []


def test_retry_of_an_external_run_stays_external(api, project, executor):
    ds = make_dataset(api)
    run = reserve(api, ds)
    api.post(f"/v1/projects/p1/runs/{run['id']}/cancel", headers=hdr("alice"))
    r = api.post(f"/v1/projects/p1/runs/{run['id']}/retry", headers=hdr("alice"))
    assert r.status_code == 202 and r.json()["executor"] == "ci" and executor.submitted == []


def test_viewer_cannot_reserve_external_runs(api, project):
    ds = make_dataset(api)
    r = api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "model": "m", "prompt_id": "p", "execute": False}, headers=hdr("bob"))
    assert r.status_code == 403


def test_default_still_executes(api, project, executor):
    ds = make_dataset(api)
    r = api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "model": "m", "prompt_id": "p"}, headers=hdr("alice"))
    assert r.status_code == 202 and len(executor.submitted) == 1


def test_only_the_reserver_or_an_approver_can_upload_an_external_result(api, project):
    ds = make_dataset(api)
    assert api.post("/v1/projects/p1/members", json={"subject": "dave", "role": "evaluator"}, headers=hdr("admin")).status_code == 201
    run = reserve(api, ds)                                       # reserved by alice
    body = {"status": "succeeded", "result": load("head.json")}
    r = api.post(f"/v1/projects/p1/runs/{run['id']}/result", json=body, headers=hdr("dave"))     # another evaluator
    assert r.status_code == 403 and "예약한 주체" in r.text
    assert api.post(f"/v1/projects/p1/runs/{run['id']}/result", json=body, headers=hdr("carol")).status_code == 200


def test_comparison_records_that_results_came_from_ci(api, project):
    ds = make_dataset(api)
    b, h = reserve(api, ds), reserve(api, ds)
    for rid, fx in ((b["id"], "base.json"), (h["id"], "head.json")):
        assert api.post(f"/v1/projects/p1/runs/{rid}/result", json={"status": "succeeded", "result": load(fx)}, headers=hdr("alice")).status_code == 200
    r = api.post("/v1/projects/p1/comparisons", json={"base_run_id": b["id"], "head_run_id": h["id"]}, headers=hdr("alice"))
    assert r.status_code == 201, r.text
    res = r.json()["result"]
    assert res["provenance"]["base_external"] is True and res["provenance"]["head_external"] is True
    assert any("외부(CI)" in a for a in res["comparison"]["advisory"])


def test_executor_failure_is_not_mistaken_for_an_external_run(api, project, executor):
    ds = make_dataset(api)
    executor.fail = True                                         # submit raises: no job_name, but this is not an external run
    r = api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "model": "m", "prompt_id": "p"}, headers=hdr("alice")).json()
    assert r["status"] == "failed" and r["external"] is False
    executor.fail = False
    retry = api.post(f"/v1/projects/p1/runs/{r['id']}/retry", headers=hdr("alice")).json()
    assert retry["external"] is False and len(executor.submitted) == 1


def test_comparison_list_says_what_was_compared(api, project):
    ds = make_dataset(api)
    b, h = reserve(api, ds), reserve(api, ds)
    for rid, fx in ((b["id"], "base.json"), (h["id"], "head.json")):
        api.post(f"/v1/projects/p1/runs/{rid}/result", json={"status": "succeeded", "result": load(fx)}, headers=hdr("alice"))
    api.post("/v1/projects/p1/comparisons", json={"base_run_id": b["id"], "head_run_id": h["id"]}, headers=hdr("alice"))
    row = api.get("/v1/projects/p1/comparisons", headers=hdr("bob")).json()[0]
    assert row["base"]["model"] and row["head"]["prompt_id"] and row["base"]["dataset"]
