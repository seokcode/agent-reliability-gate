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
    assert executor.submitted == [] and run["status"] == "running" and run["executor"] == "ci" and not run.get("job_name")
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
