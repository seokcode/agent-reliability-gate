"""#328: observe-mode decisions are stored with their real decision and mode, and never report a blocking exit code."""
from .conftest import hdr
from .test_api import make_dataset, run_with_result


def _decide(api, mode=None, approve=False):
    ds = make_dataset(api)
    base = run_with_result(api, ds, "base.json", "base")
    head = run_with_result(api, ds, "head.json", "head")
    cid = api.post("/v1/projects/p1/comparisons", json={"base_run_id": base, "head_run_id": head}, headers=hdr("alice")).json()["id"]
    spec = {"version": 1, "name": "p", "rules": [{"metric": "correctness", "max_drop_pp": 3.0}], **({"mode": mode} if mode else {})}
    pid = api.post("/v1/projects/p1/policies", json={"spec": spec}, headers=hdr("alice")).json()["id"]
    if approve:
        assert api.post(f"/v1/projects/p1/policies/{pid}/approve-thresholds", json={"evidence": "관찰 모드 시험"}, headers=hdr("carol")).status_code == 200
    return api.post(f"/v1/projects/p1/comparisons/{cid}/decision", json={"policy_id": pid}, headers=hdr("alice"))


def test_observe_decision_is_stored_as_fail_with_exit_zero_and_mode(api, project):
    r = _decide(api, "observe", approve=True)
    d = r.json()
    assert r.status_code == 201 and d["decision"] == "fail" and d["exit_code"] == 0 and d["mode"] == "observe"
    listed = api.get(f"/v1/projects/p1/comparisons/{d['comparison_id']}/decisions", headers=hdr("bob")).json()
    assert listed[0]["decision"] == "fail" and listed[0]["mode"] == "observe"
    s = api.get("/v1/projects/p1/decisions/stats", headers=hdr("bob")).json()
    assert s["decisions"]["fail"] == 1 and s["by_mode"] == {"observe": 1} and s["observed_would_block"] == 1


def test_default_policy_still_blocks_and_records_enforce(api, project):
    d = _decide(api).json()
    assert d["decision"] == "fail" and d["exit_code"] == 1 and d["mode"] == "enforce"


def test_invalid_mode_is_rejected_when_the_policy_is_registered(api, project):
    r = api.post("/v1/projects/p1/policies", json={"spec": {"version": 1, "name": "p", "mode": "shadow", "rules": [{"metric": "correctness", "max_drop_pp": 3.0}]}}, headers=hdr("alice"))
    assert r.status_code == 422


def test_observe_has_no_effect_until_an_approver_approves_the_policy(api, project):
    """미승인 정책(evaluator 가 등록)으로 차단을 끌 수 없다: observe 는 enforce 로 적용되고 그렇게 기록된다."""
    d = _decide(api, "observe", approve=False).json()
    assert d["decision"] == "fail" and d["exit_code"] == 1 and d["mode"] == "enforce"


def test_stored_policy_with_unknown_key_answers_422_at_decision_time(api, project, engine):
    """#498 이전에 저장된 정책에 모르는 키가 있으면 결정할 때 500 이 아니라 이유가 담긴 422 다."""
    from sqlalchemy.orm import Session
    from arg.db.models import Policy
    ds = make_dataset(api)
    base = run_with_result(api, ds, "base.json", "base")
    head = run_with_result(api, ds, "head.json", "head")
    cid = api.post("/v1/projects/p1/comparisons", json={"base_run_id": base, "head_run_id": head}, headers=hdr("alice")).json()["id"]
    spec = {"version": 1, "name": "p", "rules": [{"metric": "correctness", "max_drop_pp": 3.0}]}
    pid = api.post("/v1/projects/p1/policies", json={"spec": spec}, headers=hdr("alice")).json()["id"]
    with Session(engine) as db:
        row = db.query(Policy).one()
        row.spec = {**spec, "on_warm": "require_approval"}
        db.commit()
    r = api.post(f"/v1/projects/p1/comparisons/{cid}/decision", json={"policy_id": pid}, headers=hdr("alice"))
    assert r.status_code == 422 and "on_warm" in r.json()["detail"]


def test_stored_approval_key_is_checked_before_the_server_replaces_the_block(api, project, engine):
    """#498: 서버는 approval 을 DB 상태로 덮어쓴다. 덮어쓰기 전에 검증해야 저장된 오타·없는 설정이 드러나고, 그런 정책은 승인도 안 된다."""
    from sqlalchemy.orm import Session
    from arg.db.models import Policy
    ds = make_dataset(api)
    base = run_with_result(api, ds, "base.json", "base")
    head = run_with_result(api, ds, "head.json", "head")
    cid = api.post("/v1/projects/p1/comparisons", json={"base_run_id": base, "head_run_id": head}, headers=hdr("alice")).json()["id"]
    spec = {"version": 1, "name": "p", "rules": [{"metric": "correctness", "max_drop_pp": 3.0}]}
    pid = api.post("/v1/projects/p1/policies", json={"spec": spec}, headers=hdr("alice")).json()["id"]
    with Session(engine) as db:
        db.query(Policy).one().spec = {**spec, "approval": {"approvers": ["carol"]}}
        db.commit()
    r = api.post(f"/v1/projects/p1/comparisons/{cid}/decision", json={"policy_id": pid}, headers=hdr("alice"))
    assert r.status_code == 422 and "approvers" in r.json()["detail"]
    a = api.post(f"/v1/projects/p1/policies/{pid}/approve-thresholds", json={"evidence": "저장 정책 시험"}, headers=hdr("carol"))
    assert a.status_code == 422 and "approvers" in a.json()["detail"]
