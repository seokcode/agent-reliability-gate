"""실행과 프롬프트 저장소 버전의 연결, 실행 조회 응답의 모델·프롬프트 버전 요약.

프롬프트 저장소(#57)에는 버전이 이미 붙었지만 평가 실행이 그 버전을 가리키지 않았다. 이제 prompt_id 를 `name@vN`·`name:라벨`·이름(최신)으로 받아
저장소 버전으로 해석하고(Run.prompt_version_id, prompt_id=name@vN), Job 에 출처를 넘긴다."""
from __future__ import annotations

import json

from .conftest import hdr, load
from .test_api import make_dataset


def _prompt(api, name="greet", body="classify {evidence}"):
    r = api.post("/v1/projects/p1/prompts", json={"name": name, "body": body}, headers=hdr("alice"))
    assert r.status_code == 201, r.text
    return r.json()


def _submit(api, ds, prompt_id, **extra):
    return api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "model": "solar-mini4", "prompt_id": prompt_id, "ref": "head", **extra},
                    headers=hdr("alice"))


def test_run_with_name_at_version_is_linked_to_that_registry_version(api, project, executor):
    v1, v2 = _prompt(api, body="v1 {evidence}"), _prompt(api, body="v2 {evidence}")
    ds = make_dataset(api)
    r = _submit(api, ds, "greet@v1")
    assert r.status_code == 202, r.text
    run = r.json()
    assert run["prompt_id"] == "greet@v1" and run["prompt"] == {"ref": "greet@v1", "name": "greet", "version": 1, "prompt_version_id": v1["id"], "linked": True}
    assert run["warnings"] == [] and v2["version"] == 2
    req = executor.submitted[-1]
    assert req.prompt_id == "greet@v1" and req.prompt_source == "registry"
    got = api.get(f"/v1/projects/p1/runs/{run['id']}", headers=hdr("bob")).json()
    assert got["prompt"]["prompt_version_id"] == v1["id"] and got["versions"] is None      # 결과가 올라오기 전에는 모델 버전 요약이 없다


def test_plain_name_resolves_to_latest_with_a_warning_and_label_resolves_to_its_version(api, project, executor):
    v1, v2 = _prompt(api), _prompt(api)
    assert api.put("/v1/projects/p1/prompts/greet/labels", json={"label": "staging", "prompt_id": v1["id"]}, headers=hdr("alice")).status_code == 200
    ds = make_dataset(api)
    latest = _submit(api, ds, "greet").json()
    assert latest["prompt_id"] == "greet@v2" and latest["prompt"]["prompt_version_id"] == v2["id"]
    assert any("최신 버전(v2)으로 해석됐다" in w for w in latest["warnings"])
    assert _submit(api, ds, "greet:latest").json()["prompt_id"] == "greet@v2"
    staged = _submit(api, ds, "greet:staging").json()
    assert staged["prompt_id"] == "greet@v1" and staged["prompt"]["prompt_version_id"] == v1["id"] and staged["warnings"] == []


def test_unknown_registry_version_or_label_is_rejected(api, project, executor):
    _prompt(api)
    ds = make_dataset(api)
    assert _submit(api, ds, "greet@v9").status_code == 422
    assert _submit(api, ds, "greet:production").status_code == 422
    assert executor.submitted == []


def test_name_not_in_the_registry_runs_as_a_file_with_no_version_information(api, project, executor):
    ds = make_dataset(api)
    r = _submit(api, ds, "ci_terse")
    assert r.status_code == 202
    run = r.json()
    assert run["prompt_id"] == "ci_terse" and run["prompt"]["linked"] is False and run["prompt"]["version"] is None
    assert any("버전 정보 없음" in w for w in run["warnings"])
    assert executor.submitted[-1].prompt_source is None


def test_retry_keeps_the_registry_version(api, project, executor):
    v1 = _prompt(api)
    _prompt(api)                                   # 최신은 v2 지만 재시도는 원래 실행의 v1 을 쓴다
    ds = make_dataset(api)
    run = _submit(api, ds, "greet@v1").json()
    executor.state = "failed"
    api.get(f"/v1/projects/p1/runs/{run['id']}", headers=hdr("alice"))
    again = api.post(f"/v1/projects/p1/runs/{run['id']}/retry", headers=hdr("alice"))
    assert again.status_code == 202, again.text
    assert again.json()["prompt"]["prompt_version_id"] == v1["id"] and executor.submitted[-1].prompt_id == "greet@v1"


def test_external_run_is_linked_without_calling_the_executor(api, project, executor):
    v1 = _prompt(api)
    ds = make_dataset(api)
    run = _submit(api, ds, "greet@v1", execute=False).json()
    assert run["external"] is True and run["prompt"]["prompt_version_id"] == v1["id"] and executor.submitted == []


def test_audit_detail_records_the_prompt_version_link(api, project):
    v1 = _prompt(api)
    ds = make_dataset(api)
    _submit(api, ds, "greet@v1")
    log = api.get("/v1/projects/p1/audit?limit=50", headers=hdr("carol")).json()
    sub = next(a for a in log if a["action"] == "run.submit")
    assert sub["detail"]["prompt_id"] == "greet@v1" and sub["detail"]["prompt_version_id"] == v1["id"]


def test_prompt_version_endpoint_returns_body_and_digest_for_the_job(api, project):
    _prompt(api, body="hello\r\n{evidence}")
    r = api.get("/v1/projects/p1/prompts/greet/versions/1", headers=hdr("bob"))
    assert r.status_code == 200
    j = r.json()
    from arg.versions import prompt_digest
    assert j["body"] == "hello\r\n{evidence}" and j["digest"] == prompt_digest("hello\n{evidence}") and j["version"] == 1
    assert api.get("/v1/projects/p1/prompts/greet/versions/2", headers=hdr("bob")).status_code == 404
    assert api.get("/v1/projects/p1/prompts/none/versions/1", headers=hdr("bob")).status_code == 404


def test_run_response_after_result_upload_carries_model_and_prompt_versions(api, project):
    ds = make_dataset(api)
    run = _submit(api, ds, "x", execute=False).json()
    doc = load("head.json")
    doc["run"]["agent"].update({"prompt_id": "greet@v2", "prompt_name": "greet", "prompt_version": 2, "prompt_source": "registry", "prompt_digest": "abc",
                                "response_models": ["solar-mini4"], "response_model_counts": {"solar-mini4": 72}, "response_model_missing_calls": 0,
                                "gateway_model_names": ["openai/solar-mini4"], "gateway_versions": ["1.104.0"], "version_status": "alias_only"})
    up = api.post(f"/v1/projects/p1/runs/{run['id']}/result", json={"status": "succeeded", "result": doc}, headers=hdr("alice"))
    assert up.status_code == 200, up.text
    v = api.get(f"/v1/projects/p1/runs/{run['id']}", headers=hdr("bob")).json()["versions"]
    assert v["agent"]["status"] == "alias_only" and v["agent"]["response_model_counts"] == {"solar-mini4": 72} and v["agent"]["gateway_model_names"] == ["openai/solar-mini4"]
    assert v["prompt"] == {"id": "greet@v2", "name": "greet", "version": 2, "source": "registry", "digest": "abc"}
    assert v["judge"]["status"] == "no_record"                 # 판정 모델 기록은 이 결과에 없다(예전 필드 형식)
    json.dumps(v)


def test_old_result_without_version_records_is_shown_as_no_record(api, project):
    ds = make_dataset(api)
    run = _submit(api, ds, "x", execute=False).json()
    api.post(f"/v1/projects/p1/runs/{run['id']}/result", json={"status": "succeeded", "result": load("base.json")}, headers=hdr("alice"))
    v = api.get(f"/v1/projects/p1/runs/{run['id']}", headers=hdr("bob")).json()["versions"]
    assert v["agent"]["status"] == "no_record" and v["prompt"]["version"] is None and v["prompt"]["source"] is None
