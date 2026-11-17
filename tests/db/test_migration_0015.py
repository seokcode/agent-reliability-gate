"""Migration 0015 (api_keys owner mapping): up/down + backfill on SQLite (hand-built tables) and on PostgreSQL (real chain)."""
import importlib.util
import pathlib
import uuid

import pytest
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEFAULT = "00000000000040008000000000000001"
UID = "a" * 32


def _load():
    spec = importlib.util.spec_from_file_location("m0015", ROOT / "migrations" / "versions" / "0015_api_key_owner.py")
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
        c.execute(text("CREATE TABLE organizations (id CHAR(32) PRIMARY KEY)"))
        c.execute(text(f"INSERT INTO organizations (id) VALUES ('{DEFAULT}')"))
        c.execute(text("CREATE TABLE users (id CHAR(32) PRIMARY KEY, subject VARCHAR(200) NOT NULL)"))
        c.execute(text(f"INSERT INTO users (id, subject) VALUES ('{UID}', 'alice')"))
        c.execute(text("CREATE TABLE api_keys (id CHAR(32) PRIMARY KEY, subject VARCHAR(200) NOT NULL)"))
        c.execute(text("INSERT INTO api_keys (id, subject) VALUES ('" + "1" * 32 + "', 'alice'), ('" + "2" * 32 + "', 'token-file-bot')"))
        yield c
    eng.dispose()


def test_up_backfills_user_owner_default_org_and_down_restores(conn):
    m = _load()
    _run(conn, m.upgrade)
    cols = {c["name"]: c for c in inspect(conn).get_columns("api_keys")}
    assert cols["owner_type"]["nullable"] is False and cols["org_id"]["nullable"] is False and cols["owner_id"]["nullable"] is True
    rows = {r[0]: r[1:] for r in conn.execute(text("SELECT subject, owner_type, owner_id, org_id FROM api_keys"))}
    assert rows["alice"] == ("user", UID, DEFAULT)                 # matched by users.subject
    assert rows["token-file-bot"] == ("user", None, DEFAULT)       # no user row -> NULL owner_id, still user-owned

    _run(conn, m.downgrade)
    assert {c["name"] for c in inspect(conn).get_columns("api_keys")} == {"id", "subject"}
    assert conn.execute(text("SELECT count(*) FROM api_keys")).scalar() == 2      # data survives the round trip


def test_check_constraint_requires_owner_id_for_team_keys(conn):
    m = _load()
    _run(conn, m.upgrade)
    ins = "INSERT INTO api_keys (id, subject, owner_type, owner_id, org_id) VALUES ('{i}', 'x', 'team', {o}, '" + DEFAULT + "')"
    with pytest.raises(IntegrityError):
        conn.execute(text(ins.format(i="3" * 32, o="NULL")))
    conn.execute(text(ins.format(i="4" * 32, o=f"'{UID}'")))


@pytest.mark.requires_postgres
def test_postgres_chain_backfill_and_enum_cleanup(pg_url, monkeypatch):
    eng = create_engine(pg_url)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
    monkeypatch.setenv("ARG_DATABASE_URL", pg_url)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    command.upgrade(cfg, "0014")
    uid, kid = uuid.uuid4(), uuid.uuid4()
    with eng.begin() as c:
        c.execute(text("INSERT INTO users (id, subject, platform_admin) VALUES (:i, 'alice', false)"), {"i": uid})
        c.execute(text("INSERT INTO api_keys (id, subject, token_hash, display_suffix, scope, created_by) "
                       "VALUES (:i, 'alice', :h, 'abcd', 'project', 'admin')"), {"i": kid, "h": "f" * 64})
    command.upgrade(cfg, "0015")
    with eng.connect() as c:
        row = c.execute(text("SELECT owner_type::text, owner_id, org_id FROM api_keys")).one()
    assert row[0] == "user" and row[1] == uid and str(row[2]) == "00000000-0000-4000-8000-000000000001"
    command.downgrade(cfg, "0014")
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM pg_type WHERE typname = 'api_key_owner_type'")).scalar() == 0
        assert c.execute(text("SELECT count(*) FROM api_keys")).scalar() == 1
    command.upgrade(cfg, "head")
    eng.dispose()
