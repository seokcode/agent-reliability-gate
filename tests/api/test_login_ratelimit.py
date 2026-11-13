"""로그인 brute-force 보호(#126): rate limit 발동·리셋·윈도우 만료.

LoginRateLimiter 단위 테스트 + /auth/login 통합(429 + Retry-After).
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from arg.adapters.model_gateway import NullModelGateway
from arg.adapters.trace_store import NullTraceStore
from arg.api import passwords as pw
from arg.api.app import create_app
from arg.api.ratelimit import LoginRateLimiter
from arg.api.settings import Settings
from arg.db.models import User
from arg.db.session import make_session_factory

from .conftest import FakeExecutor, _auth

LOGIN_HDR = {"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}


# ── 단위: LoginRateLimiter ───────────────────────────────────────────────
def test_limiter_blocks_after_max_failures():
    lim = LoginRateLimiter(max_failures=3, window_seconds=60)
    t = 1000.0
    for _ in range(3):
        assert lim.retry_after("1.1.1.1", "a@x", now=t) == 0
        lim.record_failure("1.1.1.1", "a@x", now=t)
    # 3회 실패 후 차단
    assert lim.retry_after("1.1.1.1", "a@x", now=t) > 0


def test_limiter_success_reset_clears_failures():
    lim = LoginRateLimiter(max_failures=3, window_seconds=60)
    t = 1000.0
    for _ in range(3):
        lim.record_failure("1.1.1.1", "a@x", now=t)
    assert lim.retry_after("1.1.1.1", "a@x", now=t) > 0
    lim.reset("1.1.1.1", "a@x")
    assert lim.retry_after("1.1.1.1", "a@x", now=t) == 0


def test_limiter_window_expiry_allows_retry():
    lim = LoginRateLimiter(max_failures=2, window_seconds=60)
    lim.record_failure("1.1.1.1", "a@x", now=1000.0)
    lim.record_failure("1.1.1.1", "a@x", now=1001.0)
    assert lim.retry_after("1.1.1.1", "a@x", now=1002.0) > 0
    # 윈도우(60s)가 지난 뒤엔 다시 허용
    assert lim.retry_after("1.1.1.1", "a@x", now=1062.0) == 0


def test_limiter_keys_are_per_ip_and_email():
    lim = LoginRateLimiter(max_failures=1, window_seconds=60)
    lim.record_failure("1.1.1.1", "a@x", now=1000.0)
    assert lim.retry_after("1.1.1.1", "a@x", now=1000.0) > 0
    assert lim.retry_after("2.2.2.2", "a@x", now=1000.0) == 0   # 다른 IP
    assert lim.retry_after("1.1.1.1", "b@x", now=1000.0) == 0   # 다른 이메일(ip축 한도 미만)


def test_limiter_ip_axis_blocks_email_rotation():
    """한 IP 에서 이메일만 바꿔가며 돌리는 크리덴셜 스터핑은 ip 단독 축이 막는다(#126 보강)."""
    lim = LoginRateLimiter(max_failures=2, window_seconds=60)   # ip_max = 2*5 = 10
    t = 1000.0
    for i in range(10):
        # 매번 다른 이메일 → (ip,email) 축은 각 1회라 안 걸리지만 ip 축은 누적된다
        assert lim.retry_after("9.9.9.9", f"user{i}@x", now=t) == 0
        lim.record_failure("9.9.9.9", f"user{i}@x", now=t)
    # 10회(ip_max) 도달 → 새 이메일이어도 차단
    assert lim.retry_after("9.9.9.9", "fresh@x", now=t) > 0


def test_limiter_reset_keeps_ip_axis():
    """성공 로그인은 (ip,email) 만 리셋하고 ip 단독 누적은 유지한다."""
    lim = LoginRateLimiter(max_failures=2, window_seconds=60)   # ip_max = 10
    t = 1000.0
    for i in range(9):
        lim.record_failure("8.8.8.8", f"u{i}@x", now=t)
    lim.reset("8.8.8.8", "u0@x")                 # 한 계정 성공
    # ip 축은 9회 유지 → 1회 더 실패하면 10회로 차단
    lim.record_failure("8.8.8.8", "u9@x", now=t)
    assert lim.retry_after("8.8.8.8", "fresh@x", now=t) > 0


def test_limiter_key_space_is_bounded():
    """키 공간 상한을 넘으면 오래된 키부터 제거해 메모리 무한 증가를 막는다(#126 보강)."""
    lim = LoginRateLimiter(max_failures=100, window_seconds=600, max_keys=100)
    for i in range(500):
        lim.record_failure(f"10.0.{i // 256}.{i % 256}", f"u{i}@x", now=1000.0 + i)
    # 두 축 모두 상한 이내로 유지된다
    assert len(lim._pair) <= 100
    assert len(lim._ip) <= 100


def test_limiter_disabled_when_max_zero():
    lim = LoginRateLimiter(max_failures=0, window_seconds=60)
    assert not lim.enabled
    for _ in range(100):
        lim.record_failure("1.1.1.1", "a@x", now=1000.0)
    assert lim.retry_after("1.1.1.1", "a@x", now=1000.0) == 0


# ── 통합: /auth/login 429 ────────────────────────────────────────────────
@pytest.fixture
def api_rl(engine, tmp_path):
    """작은 한도(3회)로 rate limit 을 켠 클라이언트."""
    settings = Settings(insecure_cookies=True, public_origin="http://testserver",
                        login_max_failures=3, login_window_seconds=300)
    app = create_app(settings, make_session_factory(engine), _auth(tmp_path), FakeExecutor(), NullModelGateway(), NullTraceStore())
    with TestClient(app) as c:
        yield c


def _make_user(engine, email="admin@x.io", password="correcthorse1"):
    sf = make_session_factory(engine)
    with sf() as db:
        db.add(User(subject=email, email=email, email_normalized=email.lower(),
                    password_hash=pw.hash_password(password), platform_admin=True))
        db.commit()


def test_login_returns_429_after_repeated_failures(api_rl, engine):
    _make_user(engine)
    # 3회 실패 → 4번째는 429 + Retry-After
    for _ in range(3):
        r = api_rl.post("/auth/login", json={"email": "admin@x.io", "password": "wrong"}, headers=LOGIN_HDR)
        assert r.status_code == 401
    r = api_rl.post("/auth/login", json={"email": "admin@x.io", "password": "wrong"}, headers=LOGIN_HDR)
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) >= 1


def test_successful_login_not_blocked_within_limit(api_rl, engine):
    _make_user(engine)
    # 2회 실패(한도 3 미만) 후 올바른 비번은 통과
    for _ in range(2):
        api_rl.post("/auth/login", json={"email": "admin@x.io", "password": "wrong"}, headers=LOGIN_HDR)
    r = api_rl.post("/auth/login", json={"email": "admin@x.io", "password": "correcthorse1"}, headers=LOGIN_HDR)
    assert r.status_code == 200
    # 성공 후 실패 카운트 리셋 → 다시 실패해도 바로 차단되지 않는다
    r2 = api_rl.post("/auth/login", json={"email": "admin@x.io", "password": "wrong"}, headers=LOGIN_HDR)
    assert r2.status_code == 401


# ── 클라이언트 IP 정규화(2026-11-12): 위조된 비-IP 값이 잠금 키·감사 기록을 불리지 못한다 ───────────
@pytest.mark.parametrize("host, expected", [
    ("203.0.113.7", "203.0.113.7"),
    ("2001:db8::1", "2001:db8::1"),
    ("2001:DB8:0::1", "2001:db8::1"),             # 같은 주소의 다른 표기는 한 키로 센다
    ("not-an-ip", "invalid"),
    ("x" * 4096, "invalid"),
    ("", "invalid"),
])
def test_client_ip_is_normalized_or_bucketed(host, expected):
    from types import SimpleNamespace

    from arg.api.auth_routes import _client_ip
    req = SimpleNamespace(client=SimpleNamespace(host=host) if host else None)
    assert _client_ip(req) == expected
