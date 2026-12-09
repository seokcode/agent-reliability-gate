"""2차 피드백(#329·#335·#336·#337·#338·#348): 결정 부가 정보 저장, 승인 시각, 통계 정의 옵션."""
from .conftest import hdr
from .test_api import make_dataset, run_with_result


def _decide(api, spec_extra: dict, approve=True):
    ds = make_dataset(api)
    if approve:
        assert api.post(f"/v1/projects/p1/datasets/{ds['id']}/approve", json={"evidence": "검수 완료 시험"}, headers=hdr("carol")).status_code == 200
    base = run_with_result(api, ds, "base.json", "base")
    head = run_with_result(api, ds, "head.json", "head")
    cid = api.post("/v1/projects/p1/comparisons", json={"base_run_id": base, "head_run_id": head}, headers=hdr("alice")).json()["id"]
    spec = {"version": 1, "name": "team-x", "rules": [{"metric": "correctness", "max_drop_pp": 3.0, "severity": "warn"}], **spec_extra}
    pid = api.post("/v1/projects/p1/policies", json={"spec": spec}, headers=hdr("alice")).json()["id"]
    if approve:
        assert api.post(f"/v1/projects/p1/policies/{pid}/approve-thresholds", json={"evidence": "팀 정책 승인 시험 기록"}, headers=hdr("carol")).status_code == 200
    return api.post(f"/v1/projects/p1/comparisons/{cid}/decision", json={"policy_id": pid}, headers=hdr("alice"))


def test_require_approval_warn_is_stored_and_override_records_time(api, project):
    r = _decide(api, {"on_warn": "require_approval"})
    d = r.json()
    assert r.status_code == 201 and d["decision"] == "warn", d
    assert d["requires_approval"] is True and d["exit_code"] == 1 and d["policy"]["name"] == "team-x"
    o = api.post(f"/v1/projects/p1/decisions/{d['id']}/override", json={"reason": "비용 증가는 계획된 변경이라 승인한다(시험)"}, headers=hdr("carol"))
    assert o.status_code == 200 and o.json()["overridden_at"]
    s = api.get("/v1/projects/p1/decisions/stats?warn_counts_as=by_approval", headers=hdr("bob")).json()
    assert s["rate_denominators"]["warn_counts_as"] == "by_approval"


def test_stats_reject_unknown_warn_definition(api, project):
    assert api.get("/v1/projects/p1/decisions/stats?warn_counts_as=nope", headers=hdr("bob")).status_code == 422


def test_stats_have_enforced_blocked_and_policy_split(api, project):
    _decide(api, {})
    s = api.get("/v1/projects/p1/decisions/stats", headers=hdr("bob")).json()
    assert "enforced_blocked" in s and "awaiting_approval" in s and sum(s["by_policy"].values()) == s["n"]


def test_policy_approvers_restrict_who_can_override(api, project):
    """P3: 정책에 approvers 가 있으면 프로젝트 approver 역할이어도 목록 밖이면 403, 목록 안이면 승인된다. 없으면 기존 동작."""
    d = _decide(api, {"on_warn": "require_approval", "approvers": ["someone-else"]}).json()
    assert d["decision"] == "warn"
    denied = api.post(f"/v1/projects/p1/decisions/{d['id']}/override", json={"reason": "승인자 목록 밖이라 거절돼야 한다(시험)"}, headers=hdr("carol"))
    assert denied.status_code == 403


def test_policy_approvers_allow_listed_person(api, project):
    d2 = _decide(api, {"on_warn": "require_approval", "approvers": ["carol"]}).json()
    ok = api.post(f"/v1/projects/p1/decisions/{d2['id']}/override", json={"reason": "승인자 목록 안이라 승인된다(시험)"}, headers=hdr("carol"))
    assert ok.status_code == 200
