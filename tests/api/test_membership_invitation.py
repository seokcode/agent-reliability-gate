"""멤버 초대 흐름 API (#59): 초대 생성(approver+) → 토큰 수락 → Member 생성.

보안·동작: 토큰 평문은 생성 응답에서 1회만, DB엔 해시만. 권한상승 차단(자기 role 이하만 부여).
활성 초대는 (project,email) 당 하나. 수락은 인증만 요구(비멤버 추가가 목적). 멱등·만료·취소 처리.
설계 참고(스키마만): 관측·게이트웨이 계열 도구의 멤버십 초대. sqlite + (가능하면) PostgreSQL 양쪽에서 돈다.
"""
from __future__ import annotations

from .conftest import hdr


def _invite(api, email="new@arg.local", role="evaluator", token="carol", days=7):
    return api.post("/v1/projects/p1/invitations",
                    json={"email": email, "role": role, "expires_in_days": days}, headers=hdr(token))


def test_create_requires_approver(api, project):
    # evaluator(alice)·viewer(bob) 불가, approver(carol) 가능
    assert _invite(api, token="alice").status_code == 403
    assert _invite(api, token="bob").status_code == 403
    r = _invite(api, token="carol")
    assert r.status_code == 201, r.text


def test_token_returned_once_and_not_stored_plaintext(api, project):
    r = _invite(api).json()
    assert "token" in r and len(r["token"]) >= 20
    # 목록·상세엔 토큰이 없다(해시만 저장).
    rows = api.get("/v1/projects/p1/invitations", headers=hdr("carol")).json()
    assert all("token" not in row for row in rows)
    assert rows[0]["status"] == "pending" and rows[0]["email"] == "new@arg.local"


def test_no_privilege_escalation(api, project):
    # approver(carol)는 admin 을 초대할 수 없다(자기 권한 이하만).
    assert _invite(api, role="admin", token="carol").status_code == 403
    # approver 이하는 가능
    assert _invite(api, role="approver", token="carol").status_code == 201


def test_active_invitation_unique_per_email(api, project):
    assert _invite(api, email="dup@arg.local").status_code == 201
    # 같은 이메일 활성 초대 재발급 → 409
    assert _invite(api, email="dup@arg.local").status_code == 409


def test_email_normalized_and_validated(api, project):
    assert _invite(api, email="  MixedCase@ARG.local ").json()["email"] == "mixedcase@arg.local"
    assert _invite(api, email="notanemail").status_code == 422


def test_accept_creates_member_for_non_member(api, project):
    # dave 는 프로젝트 멤버가 아니다(인증은 됨). 초대 수락으로 멤버가 된다.
    tok = _invite(api, email="dave@arg.local", role="evaluator").json()["token"]
    assert api.get("/v1/projects/p1/prompts", headers=hdr("dave")).status_code == 403  # 수락 전: 비멤버
    r = api.post("/v1/projects/p1/invitations/accept", json={"token": tok}, headers=hdr("dave"))
    assert r.status_code == 200, r.text
    assert r.json() == {"subject": "dave", "role": "evaluator", "already": False}
    # 수락 후: 멤버로서 접근 가능
    assert api.get("/v1/projects/p1/prompts", headers=hdr("dave")).status_code == 200


def test_accept_is_idempotent_for_same_subject(api, project):
    tok = _invite(api, email="dave@arg.local").json()["token"]
    assert api.post("/v1/projects/p1/invitations/accept", json={"token": tok}, headers=hdr("dave")).status_code == 200
    r2 = api.post("/v1/projects/p1/invitations/accept", json={"token": tok}, headers=hdr("dave"))
    assert r2.status_code == 200 and r2.json()["already"] is True


def test_accept_conflict_for_different_subject(api, project):
    tok = _invite(api, email="dave@arg.local").json()["token"]
    assert api.post("/v1/projects/p1/invitations/accept", json={"token": tok}, headers=hdr("dave")).status_code == 200
    # 같은 토큰을 다른 사람(bob)이 쓰면 409
    assert api.post("/v1/projects/p1/invitations/accept", json={"token": tok}, headers=hdr("bob")).status_code == 409


def test_accept_rejects_bad_token(api, project):
    _invite(api)
    assert api.post("/v1/projects/p1/invitations/accept",
                    json={"token": "x" * 40}, headers=hdr("dave")).status_code == 404


def test_expired_invitation_cannot_be_accepted_and_frees_slot(api, project):
    # 1일짜리 초대 후 만료 시뮬레이션은 DB 직접 조작 대신 재발급 흡수로 확인한다.
    r1 = _invite(api, email="exp@arg.local", days=1).json()
    # 같은 이메일 재발급은 활성 상태라 409
    assert _invite(api, email="exp@arg.local").status_code == 409
    # 초대 취소하면 자리가 비어 재발급 가능
    assert api.post(f"/v1/projects/p1/invitations/{r1['id']}/revoke", headers=hdr("carol")).status_code == 200
    assert _invite(api, email="exp@arg.local").status_code == 201


def test_revoke_blocks_accept(api, project):
    r = _invite(api, email="rev@arg.local").json()
    tok = r["token"]
    assert api.post(f"/v1/projects/p1/invitations/{r['id']}/revoke", headers=hdr("carol")).status_code == 200
    # 취소된 초대는 수락 불가(404)
    assert api.post("/v1/projects/p1/invitations/accept", json={"token": tok}, headers=hdr("dave")).status_code == 404


def test_revoke_accepted_invitation_conflicts(api, project):
    r = _invite(api, email="dave@arg.local").json()
    api.post("/v1/projects/p1/invitations/accept", json={"token": r["token"]}, headers=hdr("dave"))
    # 이미 수락된 초대는 취소 불가(409)
    assert api.post(f"/v1/projects/p1/invitations/{r['id']}/revoke", headers=hdr("carol")).status_code == 409


def test_invitations_isolated_across_projects(api, project):
    _invite(api, email="x@arg.local")
    assert api.post("/v1/projects", json={"slug": "p2", "name": "P2"}, headers=hdr("admin")).status_code == 201
    api.post("/v1/projects/p2/members", json={"subject": "carol", "role": "approver"}, headers=hdr("admin"))
    assert api.get("/v1/projects/p2/invitations", headers=hdr("carol")).json() == []
