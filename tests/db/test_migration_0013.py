"""Migration 0013 up/down on SQLite (batch_alter_table path). The full chain only runs on PostgreSQL
(tests/db/test_migrations.py), so this applies 0013 alone to a hand-built pre-0013 `projects` table."""
import importlib.util
import pathlib

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEFAULT = "00000000000040008000000000000001"      # sa.Uuid on SQLite stores 32 hex chars


def _load():
    spec = importlib.util.spec_from_file_location("m0013", ROOT / "migrations" / "versions" / "0013_tenancy_overlay.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def conn():
    eng = create_engine("sqlite://")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE projects (id CHAR(32) PRIMARY KEY, slug VARCHAR(64) NOT NULL, name VARCHAR(200) NOT NULL)"))
        c.execute(text("INSERT INTO projects (id, slug, name) VALUES ('a'||'0000000000000000000000000000000', 'p1', 'P1')"))
        yield c
    eng.dispose()


def _run(conn, fn):
    with Operations.context(MigrationContext.configure(conn)):
        fn()


def test_up_backfills_default_org_and_down_restores(conn):
    m = _load()
    _run(conn, m.upgrade)
    insp = inspect(conn)
    assert {"organizations", "teams", "team_members"} <= set(insp.get_table_names())
    cols = {c["name"]: c for c in insp.get_columns("projects")}
    assert cols["org_id"]["nullable"] is False and cols["team_id"]["nullable"] is True
    assert conn.execute(text("SELECT org_id FROM projects")).scalar() == DEFAULT
    assert conn.execute(text("SELECT slug FROM organizations")).scalar() == "default"

    _run(conn, m.downgrade)
    insp = inspect(conn)
    assert not ({"organizations", "teams", "team_members"} & set(insp.get_table_names()))
    assert {c["name"] for c in insp.get_columns("projects")} == {"id", "slug", "name"}
    assert conn.execute(text("SELECT slug FROM projects")).scalar() == "p1"      # data survives the round trip
