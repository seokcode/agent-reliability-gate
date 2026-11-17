"""Migration 0014 (org_members) up/down on SQLite, applied on top of a hand-built `organizations` table."""
import importlib.util
import pathlib

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _load():
    spec = importlib.util.spec_from_file_location("m0014", ROOT / "migrations" / "versions" / "0014_org_members.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def conn():
    eng = create_engine("sqlite://")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE organizations (id CHAR(32) PRIMARY KEY)"))
        c.execute(text("INSERT INTO organizations (id) VALUES ('a0000000000000000000000000000000')"))
        yield c
    eng.dispose()


def _run(conn, fn):
    with Operations.context(MigrationContext.configure(conn)):
        fn()


def test_up_creates_table_with_unique_pair_and_subject_index_then_down_removes_it(conn):
    m = _load()
    _run(conn, m.upgrade)
    insp = inspect(conn)
    assert "org_members" in insp.get_table_names()
    assert {i["name"] for i in insp.get_indexes("org_members")} >= {"ix_org_members_subject", "ix_org_members_org_id"}
    ins = "INSERT INTO org_members (id, org_id, subject, role) VALUES ('{i}', 'a0000000000000000000000000000000', 'x', 'member')"
    conn.execute(text(ins.format(i="b" * 32)))
    with pytest.raises(IntegrityError):
        conn.execute(text(ins.format(i="c" * 32)))
    _run(conn, m.downgrade)
    assert "org_members" not in inspect(conn).get_table_names()
