"""실행 상태가 실제와 맞는지: 결과 없이 종료, 시간 초과, 재시도, 늦게 도착한 결과."""
from arg.api.settings import Settings

from .conftest import hdr, load
from .test_api import make_dataset


def submit(api, ds, token="alice"):
    r = api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "model": "m", "prompt_id": "p", "ref": "head"}, headers=hdr(token))
    assert r.status_code == 202, r.text
    return r.json()


def get(api, rid, token="bob"):
    return api.get(f"/v1/projects/p1/runs/{rid}", headers=hdr(token)).json()


def test_run_request_carries_dataset_digest(api, project, executor):
    ds = make_dataset(api)
    submit(api, ds)
    assert executor.submitted[0].dataset_digest == ds["digest"] and executor.submitted[0].project_slug == "p1"


def test_process_exit_without_result_becomes_failed(api, project, executor):
    ds = make_dataset(api)
    run = submit(api, ds)
    assert get(api, run["id"])["status"] == "running"
    executor.state = "failed"                                    # 프로세스가 결과를 올리지 않고 죽었다
    after = get(api, run["id"])
    assert after["status"] == "failed" and "결과를 올리지 않고" in after["error"]
    log = api.get("/v1/projects/p1/audit?limit=50", headers=hdr("carol")).json()
    assert any(a["actor"] == "system" and a["action"] == "run.reconcile_failed" for a in log)


def test_timeout_marks_timed_out_and_cancels_job(api, project, executor):
    ds = make_dataset(api)
    run = submit(api, ds)
    api.app.state.settings = Settings(run_timeout_seconds=0)     # 즉시 시간 초과
    after = get(api, run["id"])
    assert after["status"] == "timed_out" and "시간 초과" in after["error"]
    assert executor.cancelled == [run["job_name"]]
    # 시간 초과된 실행에 늦게 도착한 결과는 받지 않는다
    late = api.post(f"/v1/projects/p1/runs/{run['id']}/result", json={"status": "succeeded", "result": load("base.json")}, headers=hdr("alice"))
    assert late.status_code == 409


def test_retry_creates_new_run_only_for_ended_runs(api, project, executor):
    ds = make_dataset(api)
    run = submit(api, ds)
    assert api.post(f"/v1/projects/p1/runs/{run['id']}/retry", headers=hdr("alice")).status_code == 409        # 아직 실행 중
    api.post(f"/v1/projects/p1/runs/{run['id']}/cancel", headers=hdr("alice"))
    r = api.post(f"/v1/projects/p1/runs/{run['id']}/retry", headers=hdr("alice"))
    assert r.status_code == 202 and r.json()["retry_of"] == run["id"] and r.json()["id"] != run["id"]
    assert r.json()["status"] == "running" and len(executor.submitted) == 2
    assert get(api, run["id"])["status"] == "cancelled"                                                         # 원래 기록은 보존
    assert api.post(f"/v1/projects/p1/runs/{run['id']}/retry", headers=hdr("bob")).status_code == 403          # viewer 불가
    log = api.get("/v1/projects/p1/audit?limit=50", headers=hdr("carol")).json()
    assert any(a["action"] == "run.retry" and a["detail"]["retry_of"] == run["id"] for a in log)


def test_succeeded_run_is_not_reconciled_and_cannot_retry(api, project, executor):
    ds = make_dataset(api)
    run = submit(api, ds)
    assert api.post(f"/v1/projects/p1/runs/{run['id']}/result", json={"status": "succeeded", "result": load("base.json")}, headers=hdr("alice")).status_code == 200
    executor.state = "failed"
    assert get(api, run["id"])["status"] == "succeeded"
    assert api.post(f"/v1/projects/p1/runs/{run['id']}/retry", headers=hdr("alice")).status_code == 409


def test_run_error_shows_why_the_executor_could_not_start_the_job(api, project, executor):
    """#73: 실행기가 시작 실패 사유(예: 모델 키 Secret 없음)를 알면 run 의 error 에 그 사유가 나온다."""
    executor.problem = lambda job: 'CreateContainerConfigError: secret "arg-eval-model-key" not found'
    ds = make_dataset(api)
    run = submit(api, ds)
    executor.state = "failed"
    after = get(api, run["id"])
    assert after["status"] == "failed" and "시작하지 못했다" in after["error"] and "arg-eval-model-key" in after["error"]
