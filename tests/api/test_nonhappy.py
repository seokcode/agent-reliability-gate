"""non-happy-path 시험(#9): 권한 거부, DB 장애, 평가 Job 실패, 결과 스키마 위반.
이미 test_api.py·test_run_lifecycle.py 에 있는 정상 흐름·일부 거부 시험과 겹치지 않는 빈 곳만 채운다.
환경: 로컬 Windows PC 1대, SQLite 와 PostgreSQL 컨테이너(해당 fixture 가 있을 때). 클러스터 시험이 아니다."""
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from arg.adapters.model_gateway import NullModelGateway
from arg.adapters.trace_store import NullTraceStore
from arg.api.app import create_app
from arg.api.settings import Settings

from .conftest import _auth, hdr, load
from .test_api import make_dataset
from .test_run_lifecycle import submit

ID = str(uuid.uuid4())
# (메서드, 경로 템플릿, 필요한 최소 역할). 본문은 권한 검사가 먼저라 비워도 된다.
ENDPOINTS = [
    ("GET", "/v1/projects/p1", "viewer"),
    ("GET", "/v1/projects/p1/datasets", "viewer"),
    ("POST", "/v1/projects/p1/datasets", "evaluator"),
    ("POST", f"/v1/projects/p1/datasets/{ID}/approve", "approver"),
    ("GET", "/v1/projects/p1/policies", "viewer"),
    ("POST", "/v1/projects/p1/policies", "evaluator"),
    ("POST", f"/v1/projects/p1/policies/{ID}/approve-thresholds", "approver"),
    ("GET", "/v1/projects/p1/runs", "viewer"),
    ("POST", "/v1/projects/p1/runs", "evaluator"),
    ("POST", f"/v1/projects/p1/runs/{ID}/cancel", "evaluator"),
    ("POST", f"/v1/projects/p1/runs/{ID}/retry", "evaluator"),
    ("POST", f"/v1/projects/p1/runs/{ID}/result", "evaluator"),
    ("GET", f"/v1/projects/p1/runs/{ID}/review-queue", "viewer"),
    ("POST", f"/v1/projects/p1/runs/{ID}/review/x", "evaluator"),
    ("GET", "/v1/projects/p1/comparisons", "viewer"),
    ("POST", "/v1/projects/p1/comparisons", "evaluator"),
    ("POST", f"/v1/projects/p1/comparisons/{ID}/decision", "evaluator"),
    ("POST", f"/v1/projects/p1/decisions/{ID}/override", "approver"),
    ("GET", "/v1/projects/p1/decisions", "viewer"),
    ("GET", "/v1/projects/p1/members", "admin"),
    ("POST", "/v1/projects/p1/members", "admin"),
]
ORDER = ["viewer", "evaluator", "approver", "admin"]
TOKEN_FOR_ROLE = {"viewer": "bob", "evaluator": "alice", "approver": "carol"}      # conftest 의 멤버: alice=evaluator, bob=viewer, carol=approver


@pytest.mark.parametrize("method,path,need", ENDPOINTS)
def test_every_project_route_rejects_missing_wrong_and_insufficient_credentials(api, project, method, path, need):
    assert api.request(method, path).status_code == 401                                              # 토큰 없음
    assert api.request(method, path, headers={"Authorization": "Bearer nope"}).status_code == 401      # 틀린 토큰
    assert api.request(method, path, headers={"Authorization": "Basic abc"}).status_code == 401        # Bearer 가 아닌 방식
    assert api.request(method, path, headers=hdr("dave")).status_code == 403                           # 유효 토큰이지만 비멤버
    for role, token in TOKEN_FOR_ROLE.items():
        if ORDER.index(role) < ORDER.index(need):
            r = api.request(method, path, headers=hdr(token))
            assert r.status_code == 403, f"{role} 는 {method} {path} 를 할 수 없어야 한다"
            assert need in r.json()["detail"]                                                          # 필요한 역할을 알려 준다


def test_nonmember_cannot_tell_whether_project_exists(api, project):
    """비멤버에게는 없는 프로젝트와 접근 불가 프로젝트가 같은 403 이다(존재 여부 비노출). 플랫폼 관리자만 404 를 본다."""
    existing = api.get("/v1/projects/p1", headers=hdr("dave"))
    missing = api.get("/v1/projects/zzz", headers=hdr("dave"))
    assert existing.status_code == missing.status_code == 403 and existing.json() == missing.json()
    assert api.get("/v1/projects/zzz", headers=hdr("admin")).status_code == 404


def test_viewer_listing_never_leaks_other_members_or_other_projects(api, project):
    assert api.post("/v1/projects", json={"slug": "p2", "name": "다른 프로젝트"}, headers=hdr("admin")).status_code == 201
    assert api.post("/v1/projects/p2/members", json={"subject": "dave", "role": "viewer"}, headers=hdr("admin")).status_code == 201
    assert [p["slug"] for p in api.get("/v1/projects", headers=hdr("dave")).json()] == ["p2"]       # 자기 프로젝트만
    assert [p["slug"] for p in api.get("/v1/projects", headers=hdr("bob")).json()] == ["p1"]
    assert api.get("/v1/projects/p1/datasets", headers=hdr("dave")).status_code == 403              # 다른 프로젝트 데이터 접근 불가


# ---- DB 장애 -------------------------------------------------------------------------------------------------

class BrokenSession:
    def __call__(self):
        raise OperationalError("select 1", {}, Exception("connection refused (postgresql://user:SECRETPW@db:5432/arg)"))


def broken_app(tmp_path, executor):
    return create_app(Settings(), BrokenSession(), _auth(tmp_path), executor, NullModelGateway(), NullTraceStore())


def test_readyz_is_503_when_database_is_down_but_healthz_stays_ok(tmp_path, executor):
    with TestClient(broken_app(tmp_path, executor)) as c:
        assert c.get("/healthz").status_code == 200                       # 프로세스는 살아 있다
        r = c.get("/readyz")
        assert r.status_code == 503 and r.json()["database"] is False
        assert "SECRETPW" not in r.text                                   # 연결 문자열·비밀번호를 응답에 싣지 않는다


def test_api_returns_500_without_leaking_connection_details_when_database_is_down(tmp_path, executor):
    with TestClient(broken_app(tmp_path, executor), raise_server_exceptions=False) as c:
        r = c.get("/v1/projects", headers=hdr("admin"))
        assert r.status_code == 500
        assert "SECRETPW" not in r.text and "postgresql://" not in r.text and "Traceback" not in r.text
        assert c.get("/metrics").status_code == 200                       # 장애 중에도 관측 지점은 응답한다


# ---- 평가 Job 실패 -------------------------------------------------------------------------------------------

def test_executor_submit_failure_is_recorded_as_failed_with_audit(api, project, executor):
    executor.fail = True
    ds = make_dataset(api)
    r = api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "model": "m", "prompt_id": "p", "ref": "head"}, headers=hdr("alice"))
    assert r.status_code == 202 and r.json()["status"] == "failed" and "실행기 오류" in r.json()["error"]
    log = api.get("/v1/projects/p1/audit?limit=50", headers=hdr("carol")).json()
    assert any(a["action"] == "run.submit" for a in log)                  # 실패한 요청도 감사 기록이 남는다


def test_job_reports_failure_then_retry_succeeds_without_losing_history(api, project, executor):
    ds = make_dataset(api)
    run = submit(api, ds)
    up = api.post(f"/v1/projects/p1/runs/{run['id']}/result", json={"status": "failed", "error": "모델 호출 401"}, headers=hdr("alice"))
    assert up.status_code == 200 and up.json()["status"] == "failed" and "401" in up.json()["error"]
    again = api.post(f"/v1/projects/p1/runs/{run['id']}/result", json={"status": "succeeded", "result": load("base.json")}, headers=hdr("alice"))
    assert again.status_code in (200, 409)                                # 정책: 이미 끝난 실행에 다시 올릴 수 있는지는 구현 따름(아래에서 기록)
    retry = api.post(f"/v1/projects/p1/runs/{run['id']}/retry", headers=hdr("alice"))
    if again.status_code == 200:
        assert retry.status_code == 409                                    # 성공으로 바뀌었다면 재시도 대상이 아니다
    else:
        assert retry.status_code == 202 and retry.json()["retry_of"] == run["id"]
    old = api.get(f"/v1/projects/p1/runs/{run['id']}", headers=hdr("bob")).json()
    assert old["id"] == run["id"]                                          # 원래 기록은 사라지지 않는다


def test_failed_run_blocks_comparison_with_clear_error(api, project):
    ds = make_dataset(api)
    ok = submit(api, ds)
    assert api.post(f"/v1/projects/p1/runs/{ok['id']}/result", json={"status": "succeeded", "result": load("base.json")}, headers=hdr("alice")).status_code == 200
    bad = submit(api, ds)
    api.post(f"/v1/projects/p1/runs/{bad['id']}/result", json={"status": "failed", "error": "x"}, headers=hdr("alice"))
    r = api.post("/v1/projects/p1/comparisons", json={"base_run_id": ok["id"], "head_run_id": bad["id"]}, headers=hdr("alice"))
    assert r.status_code == 409 and "head" in r.json()["detail"]


# ---- 결과 스키마 위반 ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("mutate", [
    lambda d: d.pop("cases"),
    lambda d: d.pop("run"),
    lambda d: d["cases"][0].pop("case_id"),
    lambda d: d.update(schema_version=123),
    lambda d: d["summary"].update(metrics="not-a-list"),
])
def test_malformed_results_are_rejected_and_recorded_as_failed(api, project, mutate):
    ds = make_dataset(api)
    run = submit(api, ds)
    doc = load("base.json")
    mutate(doc)
    r = api.post(f"/v1/projects/p1/runs/{run['id']}/result", json={"status": "succeeded", "result": doc}, headers=hdr("alice"))
    assert r.status_code == 422
    after = api.get(f"/v1/projects/p1/runs/{run['id']}", headers=hdr("bob")).json()
    assert after["status"] == "failed" and "결과 형식 오류" in after["error"]
    assert "Traceback" not in r.text


def test_succeeded_without_result_and_oversized_error_are_handled(api, project):
    ds = make_dataset(api)
    run = submit(api, ds)
    assert api.post(f"/v1/projects/p1/runs/{run['id']}/result", json={"status": "succeeded"}, headers=hdr("alice")).status_code == 422
    r = api.post(f"/v1/projects/p1/runs/{run['id']}/result", json={"status": "failed", "error": "x" * 5000}, headers=hdr("alice"))
    assert r.status_code == 422                                            # 길이 제한(2000자)을 넘는 오류 문자열은 거절
