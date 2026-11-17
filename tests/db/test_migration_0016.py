"""Migration 0016 (users.must_change_password, #313): existing users are not forced; down drops the column (SQLite, hand-built table)."""
import importlib.util
import pathlib

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _load():
    spec = importlib.util.spec_from_file_location("m0016", ROOT / "migrations" / "versions" / "0016_user_must_change_password.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(conn, fn):
    with Operations.context(MigrationContext.configure(conn)):
        fn()


@pytest.fixture
def conn():
    eng = create_engine("sqlite://")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE users (id CHAR(32) PRIMARY KEY, subject VARCHAR(200) NOT NULL, platform_admin BOOLEAN NOT NULL)"))
        c.execute(text("INSERT INTO users (id, subject, platform_admin) VALUES ('" + "a" * 32 + "', 'admin', 1)"))
        yield c
    eng.dispose()


def test_up_keeps_existing_users_unforced_and_down_restores(conn):
    m = _load()
    _run(conn, m.upgrade)
    cols = {c["name"]: c for c in inspect(conn).get_columns("users")}
    assert "must_change_password" in cols and cols["must_change_password"]["nullable"] is False
    assert conn.execute(text("SELECT must_change_password FROM users WHERE subject = 'admin'")).scalar() in (0, False)   # 기존 계정은 잠기지 않는다
    # 이후 만든 계정은 true 로 넣을 수 있다
    conn.execute(text("INSERT INTO users (id, subject, platform_admin, must_change_password) VALUES ('" + "b" * 32 + "', 'new', 1, 1)"))
    assert conn.execute(text("SELECT must_change_password FROM users WHERE subject = 'new'")).scalar() in (1, True)

    _run(conn, m.downgrade)
    assert "must_change_password" not in {c["name"] for c in inspect(conn).get_columns("users")}
    assert conn.execute(text("SELECT count(*) FROM users")).scalar() == 2      # 데이터는 남는다
