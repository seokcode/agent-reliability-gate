"""0020 (#328) up/down round trip on SQLite, so it runs without PostgreSQL (the full chain is covered by test_migrations.py)."""
import importlib.util
import pathlib

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

PATH = pathlib.Path(__file__).resolve().parents[2] / "migrations" / "versions" / "0020_decision_mode.py"
spec = importlib.util.spec_from_file_location("migration_0020", PATH)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def test_mode_column_up_down_up_keeps_existing_decisions():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("create table release_decisions (id integer primary key, decision text not null)"))
        conn.execute(text("insert into release_decisions (id, decision) values (1, 'fail')"))
        cols = lambda: {c["name"] for c in inspect(conn).get_columns("release_decisions")}
        with Operations.context(MigrationContext.configure(conn)):
            m.upgrade()
            assert "mode" in cols()
            assert tuple(conn.execute(text("select decision, mode from release_decisions")).one()) == ("fail", "enforce")
            m.downgrade()
            assert "mode" not in cols()
            assert conn.execute(text("select decision from release_decisions")).scalar_one() == "fail"
            m.upgrade()
            assert "mode" in cols()
