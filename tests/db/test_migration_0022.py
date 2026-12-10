"""Migration 0022 (notification channels and outbox, #323): up creates both tables matching the models; down removes only them (SQLite)."""
import importlib.util
import pathlib

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

from arg.db.models import Base

ROOT = pathlib.Path(__file__).resolve().parents[2]
TABLES = ("notification_channels", "notification_outbox")


def _load():
    spec = importlib.util.spec_from_file_location("m0022", ROOT / "migrations" / "versions" / "0022_notification_channels.py")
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
        c.execute(text("CREATE TABLE projects (id CHAR(32) PRIMARY KEY)"))
        yield c
    eng.dispose()


def test_up_matches_models_and_down_removes_only_new_tables(conn):
    m = _load()
    assert (m.revision, m.down_revision) == ("0022", "0021")
    _run(conn, m.upgrade)
    for name in TABLES:
        cols = {c["name"]: c["nullable"] for c in inspect(conn).get_columns(name)}
        model = {c.name: c.nullable for c in Base.metadata.tables[name].columns}
        assert cols == model, name
        assert {i["name"] for i in inspect(conn).get_indexes(name)} == {i.name for i in Base.metadata.tables[name].indexes}, name

    _run(conn, m.downgrade)
    assert set(inspect(conn).get_table_names()) == {"projects"}
    _run(conn, m.upgrade)       # 다시 올릴 수 있다
    assert set(TABLES) <= set(inspect(conn).get_table_names())
