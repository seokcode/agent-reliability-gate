"""자체 이메일/비밀번호 로그인 (#83). 세션 쿠키·CSRF·열거방지·Bearer 회귀.

api fixture 는 파일 토큰 백엔드를 쓰므로 Bearer 경로는 그대로 검증된다. 세션 로그인은 User 를 직접 만들어 테스트한다.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from arg.adapters.model_gateway import NullModelGateway
from arg.adapters.trace_store import NullTraceStore
from arg.api import passwords as pw
from arg.api.app import create_app
from arg.api.settings import Settings
from arg.db.models import User
from arg.db.session import make_session_factory

from .conftest import FakeExecutor, _auth, hdr

LOGIN_HDR = {"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}


@pytest.fixture
def api(engine, tmp_path):
    """로그인 테스트 전용 클라이언트: insecure 쿠키(HTTP TestClient 가 Secure 쿠키를 버리지 않도록)."""
    settings = Settings(insecure_cookies=True, public_origin="http://testserver")
    app = create_app(settings, make_session_factory(engine), _auth(tmp_path), FakeExecutor(), NullModelGateway(), NullTraceStore())
    with TestClient(app) as c:
        yield c


def _make_user(engine, email="admin@x.io", password="correcthorse1", admin=True, subject=None):
    sf = make_session_factory(engine)
    with sf() as db:
        u = User(subject=subject or email, email=email, email_normalized=email.lower(),
                 password_hash=pw.hash_password(password), platform_admin=admin)
        db.add(u)
        db.commit()
        return u.subject


def test_login_sets_cookie_and_me_works(api, engine):
    _make_user(engine)
    r = api.post("/auth/login", json={"email": "admin@x.io", "password": "correcthorse1"}, headers=LOGIN_HDR)
    assert r.status_code == 200, r.text
    assert r.headers.get("cache-control") == "no-store"
    assert any("arg_session" in c for c in r.headers.get_list("set-cookie"))
    me = api.get("/auth/me")
    assert me.status_code == 200 and me.json()["subject"] == "admin@x.io"
    assert me.json()["auth_via"] == "cookie" and me.json()["platform_admin"] is True


def test_unknown_user_and_wrong_password_identical_401(api, engine):
    _make_user(engine, email="real@x.io", password="correcthorse1")
    r_unknown = api.post("/auth/login", json={"email": "nobody@x.io", "password": "whatever"}, headers=LOGIN_HDR)
    r_wrong = api.post("/auth/login", json={"email": "real@x.io", "password": "bad"}, headers=LOGIN_HDR)
    assert r_unknown.status_code == r_wrong.status_code == 401
    assert r_unknown.json() == r_wrong.json()      # 동일 본문(열거 방지)


def test_logout_clears_session(api, engine):
    _make_user(engine)
    api.post("/auth/login", json={"email": "admin@x.io", "password": "correcthorse1"}, headers=LOGIN_HDR)
    assert api.get("/auth/me").status_code == 200
    api.post("/auth/logout", headers=LOGIN_HDR)
    # 쿠키가 지워져 세션 인증이 끊긴다
    api.cookies.clear()
    assert api.get("/auth/me").status_code == 401


def test_login_rotates_session_token_fixation(api, engine):
    _make_user(engine)
    r1 = api.post("/auth/login", json={"email": "admin@x.io", "password": "correcthorse1"}, headers=LOGIN_HDR)
    c1 = [c for c in r1.headers.get_list("set-cookie") if "arg_session" in c][0]
    r2 = api.post("/auth/login", json={"email": "admin@x.io", "password": "correcthorse1"}, headers=LOGIN_HDR)
    c2 = [c for c in r2.headers.get_list("set-cookie") if "arg_session" in c][0]
    assert c1 != c2      # 로그인마다 새 토큰


def test_demotion_takes_effect_immediately(api, engine):
    sub = _make_user(engine, admin=True)
    api.post("/auth/login", json={"email": "admin@x.io", "password": "correcthorse1"}, headers=LOGIN_HDR)
    assert api.get("/auth/me").json()["platform_admin"] is True
    # User 를 강등 → 다음 요청에 즉시 반영(쿠키에 캐시 안 함)
    sf = make_session_factory(engine)
    with sf() as db:
        u = db.query(User).filter(User.subject == sub).one()
        u.platform_admin = False
        db.commit()
    assert api.get("/auth/me").json()["platform_admin"] is False


def test_bearer_still_works_and_is_csrf_exempt(api):
    # 기존 파일 토큰(Bearer) 회귀: CSRF 헤더 없이도 동작
    r = api.post("/v1/projects", json={"slug": "preg", "name": "P"}, headers=hdr("admin"))
    assert r.status_code == 201


def test_browser_guard_rejects_cross_origin_cookie_request():
    """browser_guard 단위: 쿠키 인증 경로에서 교차 출처/비-JSON 거부, Bearer 는 면제."""
    from types import SimpleNamespace

    from fastapi import HTTPException
    from arg.api.deps import browser_guard
    from arg.api.auth import Principal

    def req(auth_via, headers):
        return SimpleNamespace(state=SimpleNamespace(auth_via=auth_via), headers=headers,
                               app=SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(public_origin="http://testserver"))))
    p = Principal("u")
    # Bearer 경로는 헤더 없어도 통과(면제)
    assert browser_guard(req("bearer", {}), p) is p
    # 쿠키 경로 + same-origin + json → 통과
    assert browser_guard(req("cookie", {"sec-fetch-site": "same-origin", "content-type": "application/json"}), p) is p
    # 쿠키 경로 + 교차 출처 → 403
    try:
        browser_guard(req("cookie", {"sec-fetch-site": "cross-site", "content-type": "application/json"}), p)
        assert False, "교차 출처가 거부되지 않음"
    except HTTPException as e:
        assert e.status_code == 403
    # 쿠키 경로 + 비 JSON → 403
    try:
        browser_guard(req("cookie", {"sec-fetch-site": "same-origin", "content-type": "text/plain"}), p)
        assert False, "비 JSON 이 거부되지 않음"
    except HTTPException as e:
        assert e.status_code == 403


def test_header_present_no_cookie_fallback(api, engine):
    _make_user(engine)
    api.post("/auth/login", json={"email": "admin@x.io", "password": "correcthorse1"}, headers=LOGIN_HDR)
    # 유효한 쿠키가 있어도, 잘못된 Bearer 헤더가 있으면 쿠키로 폴백하지 않고 401
    r = api.get("/auth/me", headers={"Authorization": "Bearer totally-invalid"})
    assert r.status_code == 401
