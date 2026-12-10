"""2차 피드백(#329·#335·#336·#337·#338·#348): 결정 부가 정보 저장, 승인 시각, 통계 정의 옵션."""
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from arg import gate_stats as gs
from arg.api.routes import _overridable
from arg.db.models import Decision, ReleaseDecision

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


def _comparison_id(api):
    ds = make_dataset(api)
    base = run_with_result(api, ds, "base.json", "base")
    head = run_with_result(api, ds, "head.json", "head")
    return api.post("/v1/projects/p1/comparisons", json={"base_run_id": base, "head_run_id": head}, headers=hdr("alice")).json()["id"]


def _upload_and_decide(api, cid, spec):
    pid = api.post("/v1/projects/p1/policies", json={"spec": spec}, headers=hdr("alice")).json()["id"]
    return api.post(f"/v1/projects/p1/comparisons/{cid}/decision", json={"policy_id": pid}, headers=hdr("alice")).json()


def test_new_policy_version_splits_stats_and_past_decision_keeps_its_spec(api, project):
    """#338: 서버에 올린 정책은 spec 의 version 이 늘 1 이다. 통계·결정 기록은 DB 버전으로 구분해야 한다."""
    cid = _comparison_id(api)
    spec1 = {"version": 1, "name": "team-x", "rules": [{"metric": "correctness", "max_drop_pp": 3.0}]}
    spec2 = {"version": 1, "name": "team-x", "rules": [{"metric": "correctness", "max_drop_pp": 50.0}]}

    def listed():
        return api.get(f"/v1/projects/p1/comparisons/{cid}/decisions", headers=hdr("bob")).json()

    def specs():
        return {p["version"]: p["spec"] for p in api.get("/v1/projects/p1/policies", headers=hdr("bob")).json()}

    assert _upload_and_decide(api, cid, spec1)["policy"]["version"] == 1
    before = listed()[0]
    pid2 = api.post("/v1/projects/p1/policies", json={"spec": spec2}, headers=hdr("alice")).json()["id"]
    assert listed() == [before]                                   # 새 버전을 올려도 과거 결정은 그대로다
    assert specs()[before["policy"]["version"]] == spec1          # 과거 결정이 가리키는 버전의 spec 도 그대로다
    d2 = api.post(f"/v1/projects/p1/comparisons/{cid}/decision", json={"policy_id": pid2}, headers=hdr("alice")).json()
    assert d2["policy"]["version"] == 2
    s = api.get("/v1/projects/p1/decisions/stats", headers=hdr("bob")).json()
    assert s["by_policy"] == {"team-x@v1": 1, "team-x@v2": 1}
    assert s["by_dataset"] == {"34eb73a8222d0f9f": 2}
    assert "정책 버전이 2개" in gs.markdown(s)


def test_stats_read_versions_from_the_policy_row(api, project, engine):
    """예전 행(부가 정보 없음)과, 다른 버전의 spec 에 같은 resolved.digest 가 남은 경우도 DB 버전으로 나눈다."""
    cid = _comparison_id(api)
    for drop, check_digest in ((3.0, "a" * 10), (50.0, "b" * 10)):
        _upload_and_decide(api, cid, {"version": 1, "name": "team-x", "rules": [{"metric": "correctness", "max_drop_pp": drop}],
                                      "resolved": {"digest": "same", "checks": [{"name": "pii", "metric": "pii", "digest": check_digest}]}})
    with Session(engine) as db:
        for d in db.scalars(select(ReleaseDecision)):
            d.detail = None                                       # #335 이전 행
        db.commit()
    s = api.get("/v1/projects/p1/decisions/stats", headers=hdr("bob")).json()
    assert s["by_policy"] == {"team-x@v1": 1, "team-x@v2": 1}
    assert s["by_template"] == {"pii@aaaaaaaa": 1, "pii@bbbbbbbb": 1}
    assert "평가 템플릿 버전이 2개" in gs.markdown(s)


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


def test_require_approval_warn_passes_only_after_an_approver_gives_a_reason(api, project):
    """#329: 승인 전에는 비통과, viewer 403, 사유 누락 422, approver 승인 후 통과 + 사유·대기 시간 기록."""
    d = _decide(api, {"on_warn": "require_approval"}).json()
    assert d["decision"] == "warn" and d["effective_decision"] == "warn" and d["exit_code"] == 1
    assert d["approval_wait_seconds"] is None
    url = f"/v1/projects/p1/decisions/{d['id']}/override"
    reason = "비용 증가는 계획된 변경이라 승인한다(시험)"
    assert api.post(url, json={"reason": reason}, headers=hdr("bob")).status_code == 403
    assert api.post(url, json={}, headers=hdr("carol")).status_code == 422
    assert api.post(url, json={"reason": " " * 12}, headers=hdr("carol")).status_code == 422
    o = api.post(url, json={"reason": reason}, headers=hdr("carol")).json()
    assert o["effective_decision"] == "pass" and o["decision"] == "warn" and o["override_reason"] == reason
    assert isinstance(o["approval_wait_seconds"], int) and o["approval_wait_seconds"] >= 0
    listed = api.get("/v1/projects/p1/decisions", headers=hdr("bob")).json()
    assert listed[0]["approval_wait_seconds"] == o["approval_wait_seconds"]
    log = api.get("/v1/projects/p1/audit", headers=hdr("carol")).json()
    entry = next(e for e in log if e["action"] == "decision.override")
    assert entry["detail"]["reason"] == reason and entry["detail"]["wait_seconds"] == o["approval_wait_seconds"]


def test_default_on_warn_passes_without_approval(api, project):
    d = _decide(api, {}).json()
    assert d["decision"] == "warn" and d["exit_code"] == 0 and d["requires_approval"] is False


@pytest.mark.parametrize("kind", ["not_measured", "not_comparable", "input"])
def test_fail_for_missing_evidence_cannot_be_overridden(kind):
    """#330: required 지표의 일부 미측정처럼 증거가 없어 난 fail 은 승인으로 통과시킬 수 없다."""
    reason = {"rule": "metric.card_exposure", "severity": "fail", "enforced": True, "kind": kind,
              "message": "head 의 1건은 증거가 없어 검사하지 못했다(미측정)"}
    assert _overridable(SimpleNamespace(decision=Decision.fail, reasons=[reason])) is False
    assert _overridable(SimpleNamespace(decision=Decision.fail, reasons=[{**reason, "kind": "violation"}])) is True
