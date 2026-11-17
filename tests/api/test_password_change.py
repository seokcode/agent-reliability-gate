"""첫 로그인 비밀번호 변경 강제(#313): 임시 비밀번호 계정은 비밀번호를 바꾸기 전에 다른 API 를 쓸 수 없다.

- 변경 필수 계정: /auth/login·/auth/me 응답에 must_change_password=true, /v1/* 는 403(+헤더), /auth/me·PATCH /auth/password·로그아웃은 통과.
- 변경 API: 현재 비밀번호 확인(틀리면 403, 로그인과 같은 실패 카운터), 새 비밀번호 규칙(길이·현재와 다름·식별자와 다름), 성공 시 표시 해제와 세션 교체.
- CSRF(쿠키 요청은 same-origin + JSON), Bearer 거부, 감사 기록에 비밀번호 값이 없다.
- 일반 계정(변경 필수 아님)은 영향이 없다.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from arg.adapters.model_gateway import NullModelGateway
from arg.adapters.trace_store import NullTraceStore
from arg.api import passwords as pw
from arg.api.app import create_app
from arg.api.settings import Settings
from arg.db.models import AuditLog, User
from arg.db.session import make_session_factory

from .conftest import FakeExecutor, _auth, hdr

HDR = {"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}
TEMP = "temporary-pass-1"
NEW = "brand-new-pass-2"


@pytest.fixture
def api(engine, tmp_path):
    settings = Settings(insecure_cookies=True, public_origin="http://testserver", login_max_failures=3, login_window_seconds=60)
    app = create_app(settings, make_session_factory(engine), _auth(tmp_path), FakeExecutor(), NullModelGateway(), NullTraceStore())
    with TestClient(app) as c:
        yield c


def _user(engine, email="admin", password=TEMP, must_change=True, admin=True):
    sf = make_session_factory(engine)
    with sf() as db:
        db.add(User(subject=email, email=email, email_normalized=email.lower(), password_hash=pw.hash_password(password),
                    platform_admin=admin, must_change_password=must_change))
        db.commit()


def _login(api, email="admin", password=TEMP):
    return api.post("/auth/login", json={"email": email, "password": password}, headers=HDR)


def _change(api, current=TEMP, new=NEW, headers=HDR):
    return api.patch("/auth/password", json={"current_password": current, "new_password": new}, headers=headers)


def _audit(engine, action):
    with make_session_factory(engine)() as db:
        return list(db.scalars(select(AuditLog).where(AuditLog.action == action)))


def test_login_reports_must_change_and_blocks_other_api(api, engine):
    _user(engine)
    r = _login(api)
    assert r.status_code == 200 and r.json()["must_change_password"] is True
    me = api.get("/auth/me")
    assert me.status_code == 200 and me.json()["must_change_password"] is True
    blocked = api.get("/v1/projects")
    assert blocked.status_code == 403
    assert blocked.headers.get("x-arg-password-change") == "required"
    assert "비밀번호" in blocked.json()["detail"]


def test_blocked_for_writes_too(api, engine):
    _user(engine)
    _login(api)
    r = api.post("/v1/projects", json={"slug": "p", "name": "P"}, headers=HDR)
    assert r.status_code == 403 and r.headers.get("x-arg-password-change") == "required"


def test_change_password_unlocks_and_rotates_session(api, engine):
    _user(engine)
    first = _login(api)
    old_cookie = api.cookies.get("arg_session")
    r = _change(api)
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert r.headers.get("cache-control") == "no-store"
    assert api.cookies.get("arg_session") and api.cookies.get("arg_session") != old_cookie     # 세션 교체
    assert api.get("/auth/me").json()["must_change_password"] is False
    assert api.get("/v1/projects").status_code == 200
    with make_session_factory(engine)() as db:
        u = db.scalar(select(User).where(User.subject == "admin"))
        assert u.must_change_password is False and pw.verify_password(NEW, u.password_hash)
    assert first.status_code == 200


def test_old_password_stops_working_new_works(api, engine):
    _user(engine)
    _login(api)
    assert _change(api).status_code == 200
    api.cookies.clear()
    assert _login(api, password=TEMP).status_code == 401
    ok = _login(api, password=NEW)
    assert ok.status_code == 200 and ok.json()["must_change_password"] is False


def test_wrong_current_password_is_403_and_audited_and_limited(api, engine):
    _user(engine)
    _login(api)
    for _ in range(3):
        r = _change(api, current="wrong-current-pass")
        assert r.status_code == 403
    blocked = _change(api, current="wrong-current-pass")
    assert blocked.status_code == 429 and "retry-after" in {k.lower() for k in blocked.headers}
    assert len(_audit(engine, "user.password_change.fail")) == 3
    assert len(_audit(engine, "user.password_change.ratelimited")) == 1
    with make_session_factory(engine)() as db:       # 한 번도 바뀌지 않았다
        assert pw.verify_password(TEMP, db.scalar(select(User)).password_hash)


@pytest.mark.parametrize("new,why", [("short", "길이"), (TEMP, "현재와 같음"), ("admin", "식별자와 같음")])
def test_new_password_rules(api, engine, new, why):
    _user(engine)
    _login(api)
    r = _change(api, new=new)
    assert r.status_code == 422, why
    with make_session_factory(engine)() as db:
        assert db.scalar(select(User)).must_change_password is True


def test_csrf_cross_origin_and_wrong_content_type_rejected(api, engine):
    _user(engine)
    _login(api)
    bad_origin = {"Origin": "http://evil.example", "Sec-Fetch-Site": "cross-site", "Content-Type": "application/json"}
    assert _change(api, headers=bad_origin).status_code == 403
    form = api.patch("/auth/password", data={"current_password": TEMP, "new_password": NEW},
                     headers={"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"})
    assert form.status_code == 403
    with make_session_factory(engine)() as db:
        assert db.scalar(select(User)).must_change_password is True


def test_bearer_token_cannot_change_password(api, engine):
    _user(engine)
    r = api.patch("/auth/password", json={"current_password": TEMP, "new_password": NEW}, headers={**HDR, **hdr("admin")})
    assert r.status_code == 403 and "웹 로그인 세션" in r.json()["detail"]


def test_requires_authentication(api):
    r = api.patch("/auth/password", json={"current_password": TEMP, "new_password": NEW}, headers=HDR)
    assert r.status_code == 401


def test_audit_has_no_password_values(api, engine):
    _user(engine)
    _login(api)
    assert _change(api).status_code == 200
    rows = _audit(engine, "user.password_change")
    assert len(rows) == 1 and rows[0].detail["forced"] is True and rows[0].actor == "admin"
    blob = repr([(r.action, r.detail) for r in _audit(engine, "user.password_change")])
    assert TEMP not in blob and NEW not in blob


def test_normal_account_is_not_affected(api, engine):
    _user(engine, email="alice@x.io", must_change=False)
    r = _login(api, email="alice@x.io")
    assert r.json()["must_change_password"] is False
    assert api.get("/v1/projects").status_code == 200
    # 자발적 변경도 같은 API 로 된다
    assert _change(api).status_code == 200


def test_bearer_requests_are_unaffected_by_the_flag(api, engine):
    """API 키(Bearer)는 세션 로그인과 별개라 이 강제 대상이 아니다(문서에 적은 범위)."""
    _user(engine)
    assert api.get("/v1/projects", headers=hdr("admin")).status_code == 200
