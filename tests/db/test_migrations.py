"""실제 PostgreSQL 에서 Alembic 마이그레이션이 재현 가능한지 확인한다: upgrade head -> 테이블 확인 -> downgrade base -> 재 upgrade.
이 테스트는 ARG_TEST_DATABASE_URL 이 가리키는 **일회용** DB 의 모든 객체를 지운다. 운영 DB 를 가리키지 말 것."""
import os
import pathlib

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from arg.db.models import EXPECTED_TABLES

pytestmark = pytest.mark.requires_postgres
ROOT = pathlib.Path(__file__).resolve().parents[2]


def _cfg(url, monkeypatch):
    monkeypatch.setenv("ARG_DATABASE_URL", url)
    c = Config(str(ROOT / "alembic.ini"))
    c.set_main_option("script_location", str(ROOT / "migrations"))
    return c


def _reset(engine):
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))


def _tables(engine):
    return set(inspect(engine).get_table_names()) - {"alembic_version"}


def test_upgrade_downgrade_upgrade_roundtrip(pg_url, monkeypatch):
    engine = create_engine(pg_url)
    _reset(engine)
    cfg = _cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    assert _tables(engine) == EXPECTED_TABLES
    # 열거형 타입과 인덱스까지 포함해 되돌려도 깨끗해야 한다
    command.downgrade(cfg, "base")
    assert _tables(engine) == set()
    with engine.connect() as conn:
        left = conn.execute(text("select typname from pg_type where typname in "
                                 "('member_role','run_status','run_executor','run_ref','release_decision')")).fetchall()
    assert left == [], f"downgrade 후 열거형이 남음: {left}"
    command.upgrade(cfg, "head")
    assert _tables(engine) == EXPECTED_TABLES


def test_models_match_migration_head(pg_url, monkeypatch):
    """모델을 고치고 마이그레이션을 빼먹으면 여기서 잡힌다(autogenerate diff 가 비어 있어야 한다)."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from arg.db.models import Base

    engine = create_engine(pg_url)
    _reset(engine)
    command.upgrade(_cfg(pg_url, monkeypatch), "head")
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    assert diff == [], f"모델과 마이그레이션이 다르다: {diff}"
