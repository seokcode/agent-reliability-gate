"""User/Session/Account 모델 동작 (#54). SQLite(in-memory)로 제약·관계를 검증한다.

PostgreSQL 마이그레이션 라운드트립과 모델↔마이그레이션 drift 는 test_migrations.py 가
EXPECTED_TABLES 로 자동 검증한다(여기서는 순수 ORM 동작만 본다).
"""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as OrmSession

from arg.db.models import Account, Base, Session, User


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    # SQLite 는 기본적으로 FK 를 강제하지 않는다 → ondelete CASCADE 검증을 위해 켠다.
    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with OrmSession(engine) as s:
        yield s


def _later() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1)


def test_user_subject_is_unique(session):
    session.add(User(subject="token-subject-a"))
    session.commit()
    session.add(User(subject="token-subject-a"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_user_defaults_and_optional_fields(session):
    u = User(subject="s1")
    session.add(u)
    session.commit()
    # 기본값: platform_admin False, 선택 필드는 None
    assert u.platform_admin is False
    assert u.email is None and u.display_name is None and u.last_login_at is None
    assert u.id is not None and u.created_at is not None


def test_account_provider_pair_is_unique(session):
    u = User(subject="s2")
    session.add(u)
    session.commit()
    session.add(Account(user_id=u.id, provider="github", provider_account_id="gh-123"))
    session.commit()
    # 같은 provider+account_id 는 중복 불가
    session.add(Account(user_id=u.id, provider="github", provider_account_id="gh-123"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    # provider 가 다르면 같은 account_id 허용
    session.add(Account(user_id=u.id, provider="google", provider_account_id="gh-123"))
    session.commit()


def test_session_token_hash_unique_and_fk(session):
    u = User(subject="s3")
    session.add(u)
    session.commit()
    session.add(Session(user_id=u.id, token_hash="a" * 64, expires_at=_later()))
    session.commit()
    session.add(Session(user_id=u.id, token_hash="a" * 64, expires_at=_later()))
    with pytest.raises(IntegrityError):
        session.commit()


def test_deleting_user_cascades_sessions_and_accounts(session):
    u = User(subject="s4")
    session.add(u)
    session.commit()
    session.add_all([
        Session(user_id=u.id, token_hash="b" * 64, expires_at=_later()),
        Account(user_id=u.id, provider="github", provider_account_id="gh-del"),
    ])
    session.commit()
    session.delete(u)
    session.commit()
    assert session.query(Session).count() == 0
    assert session.query(Account).count() == 0


def test_relationship_backrefs(session):
    u = User(subject="s5")
    u.sessions.append(Session(token_hash="c" * 64, expires_at=_later()))
    u.accounts.append(Account(provider="github", provider_account_id="gh-rel"))
    session.add(u)
    session.commit()
    assert len(u.sessions) == 1 and u.sessions[0].user is u
    assert len(u.accounts) == 1 and u.accounts[0].user is u
