"""API 키(#60): 토큰 생성·해시, DbTokenBackend(만료/폐기/스로틀/fail-closed), ChainAuthBackend.

SQLite in-memory 로 백엔드 동작을 검증한다. 마이그레이션 라운드트립/drift 는 test_migrations.py 가 본다.
"""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from arg.api.auth import ChainAuthBackend, DbTokenBackend, Principal, _hash, generate_token
from arg.db.models import ApiKey, Base


@pytest.fixture()
def sf():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)


def _utcnow():
    return dt.datetime.now(dt.timezone.utc)


def _make_key(sf, token_hash, **kw):
    with sf() as db:
        k = ApiKey(subject=kw.get("subject", "ci-bot"), token_hash=token_hash,
                   display_suffix=kw.get("suffix", "abcd"), scope="project", created_by="admin",
                   expires_at=kw.get("expires_at"), revoked_at=kw.get("revoked_at"),
                   last_used_at=kw.get("last_used_at"))
        db.add(k)
        db.commit()
        return k.id


def test_generate_token_shape_and_hash():
    token, token_hash, suffix = generate_token()
    assert token.startswith("arg_") and len(token) == 4 + 32
    assert token_hash == _hash(token) and len(token_hash) == 64
    assert suffix == token[-4:]


def test_valid_key_authenticates_and_is_not_admin(sf):
    token, token_hash, _ = generate_token()
    _make_key(sf, token_hash)
    p = DbTokenBackend(sf).authenticate(token)
    # DB 키는 platform_admin 을 절대 부여하지 않고, via_db_key=True 로 표시한다(키 재발급 차단용).
    assert (p.subject, p.platform_admin, p.via_db_key) == ("ci-bot", False, True)
    assert p.api_key_id                                   # 키 id 를 실행 귀속에 쓴다(#24)


def test_unknown_token_returns_none(sf):
    assert DbTokenBackend(sf).authenticate("arg_deadbeef") is None


def test_revoked_key_returns_none(sf):
    token, token_hash, _ = generate_token()
    _make_key(sf, token_hash, revoked_at=_utcnow())
    assert DbTokenBackend(sf).authenticate(token) is None


def test_expired_key_returns_none(sf):
    token, token_hash, _ = generate_token()
    _make_key(sf, token_hash, expires_at=_utcnow() - dt.timedelta(seconds=1))
    assert DbTokenBackend(sf).authenticate(token) is None


def test_future_expiry_ok(sf):
    token, token_hash, _ = generate_token()
    _make_key(sf, token_hash, expires_at=_utcnow() + dt.timedelta(days=1))
    assert DbTokenBackend(sf).authenticate(token) is not None


def test_last_used_at_is_updated_then_throttled(sf):
    token, token_hash, _ = generate_token()
    kid = _make_key(sf, token_hash)
    DbTokenBackend(sf).authenticate(token)
    with sf() as db:
        first = db.get(ApiKey, kid).last_used_at
    assert first is not None
    # 5분 스로틀: 곧바로 재인증해도 last_used_at 은 안 바뀐다
    DbTokenBackend(sf).authenticate(token)
    with sf() as db:
        second = db.get(ApiKey, kid).last_used_at
    assert second == first


def test_db_error_fails_closed():
    class Boom:
        def __call__(self):
            raise RuntimeError("db down")
    assert DbTokenBackend(Boom()).authenticate("arg_x") is None


def test_chain_prefers_first_backend():
    class Yes:
        def authenticate(self, t): return Principal("file-user", platform_admin=True)
    class No:
        def authenticate(self, t): return None
    assert ChainAuthBackend([Yes(), No()]).authenticate("t").subject == "file-user"
    assert ChainAuthBackend([No(), Yes()]).authenticate("t").subject == "file-user"
    assert ChainAuthBackend([No(), No()]).authenticate("t") is None


def test_pepper_changes_hash(monkeypatch):
    base = _hash("arg_sample")
    monkeypatch.setenv("ARG_TOKEN_PEPPER", "s3cr3t-pepper")
    peppered = _hash("arg_sample")
    assert peppered != base and len(peppered) == 64
