"""arg db CLI 헬퍼(#111) 테스트.

sqlite/postgres 파라미터화는 기존 패턴을 따른다(tests/api/conftest.py):
- sqlite: 마이그레이션 체인이 ALTER constraint 를 써서 SQLite 를 지원하지 않으므로(0007), '마이그레이션된 상태'는
  Base.metadata.create_all() + alembic_version 스탬프로 재현한다. 상태/drift/check 로직을 엔진 단위로 검증.
- postgres: 실제 `arg db upgrade` → `check` 전 과정을 운영과 같은 경로로 검증(requires_postgres).
"""
from __future__ import annotations

import pathlib

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from arg.db import admin
from arg.db.models import EXPECTED_TABLES, Base

ROOT = pathlib.Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- 순수 로직(엔진 불필요)
def test_head_revision_is_latest():
    assert admin.head_revision() == "0022"   # 단일진실: migrations/versions 의 마지막


def test_expected_tables_count():
    assert len(EXPECTED_TABLES) == 32


@pytest.mark.parametrize("url,expect_no_secret", [
    ("postgresql+psycopg://arg:supersecret@db.internal:5432/argdb", "supersecret"),
    ("postgresql://u:p@h:5432/d?sslmode=require&password=leak", "leak"),
])
def test_safe_target_masks_secrets(url, expect_no_secret):
    out = admin.safe_target(url)
    assert expect_no_secret not in out      # 비번·쿼리스트링은 노출되지 않는다
    assert "db.internal" in out or "h" in out   # 호스트는 남는다


# ---------------------------------------------------------------- 엔진 fixture (sqlite / postgres)
def _stamp_sqlite_head(engine):
    """SQLite 에서 마이그레이션 체인을 못 돌리므로, create_all 후 alembic_version 을 head 로 스탬프해 '마이그레이션된' 상태를 재현."""
    Base.metadata.create_all(engine)
    with engine.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL)"))
        c.execute(text("DELETE FROM alembic_version"))
        c.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"), {"v": admin.head_revision()})


@pytest.fixture
def empty_engine(request, tmp_path, monkeypatch):
    """마이그레이션되지 않은(빈) DB."""
    if request.param == "sqlite":
        url = f"sqlite:///{tmp_path}/empty.db"
        monkeypatch.setenv("ARG_DATABASE_URL", url)
        eng = create_engine(url)
        yield eng
        eng.dispose()
        return
    url = request.getfixturevalue("pg_url")
    monkeypatch.setenv("ARG_DATABASE_URL", url)
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
    yield eng
    eng.dispose()


PARAMS = ["sqlite", pytest.param("postgres", marks=pytest.mark.requires_postgres)]


# ---------------------------------------------------------------- db current
@pytest.mark.parametrize("empty_engine", PARAMS, indirect=True)
def test_current_on_empty_db_reports_no_revision_and_full_drift(empty_engine):
    st = admin.status(engine=empty_engine)
    assert st.head == "0022"
    assert st.current is None
    assert st.at_head is False
    # 빈 DB: 모든 EXPECTED_TABLES 가 누락
    assert st.drift.missing == frozenset(EXPECTED_TABLES)
    assert st.drift.extra == frozenset()
    assert st.drift.ok is False


@pytest.mark.parametrize("empty_engine", PARAMS, indirect=True)
def test_current_on_migrated_db_reports_head_and_no_drift(empty_engine):
    if empty_engine.dialect.name == "sqlite":
        _stamp_sqlite_head(empty_engine)
    else:
        cfg = admin.alembic_config()
        command.upgrade(cfg, "head")
    st = admin.status(engine=empty_engine)
    assert st.current == "0022"
    assert st.at_head is True
    assert st.drift.ok is True
    assert st.drift.missing == frozenset()


@pytest.mark.parametrize("empty_engine", PARAMS, indirect=True)
def test_drift_detects_extra_table(empty_engine):
    if empty_engine.dialect.name == "sqlite":
        _stamp_sqlite_head(empty_engine)
    else:
        command.upgrade(admin.alembic_config(), "head")
    with empty_engine.begin() as c:
        c.execute(text("CREATE TABLE surprise_table (id INTEGER PRIMARY KEY)"))
    drift = admin.table_drift(empty_engine)
    assert "surprise_table" in drift.extra
    assert drift.ok is False


# ---------------------------------------------------------------- db check
@pytest.mark.parametrize("empty_engine", PARAMS, indirect=True)
def test_check_fails_on_empty_db(empty_engine):
    res = admin.check()
    assert res.ok is False
    assert res.exit_code == 1      # 연결은 되지만 미마이그레이션
    assert res.reachable is True
    assert res.current is None
    assert res.pending == ["0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010", "0011", "0012", "0013", "0014", "0015", "0016", "0017", "0018", "0019", "0020", "0021", "0022"]


@pytest.mark.parametrize("empty_engine", PARAMS, indirect=True)
def test_check_passes_after_migration(empty_engine):
    if empty_engine.dialect.name == "sqlite":
        _stamp_sqlite_head(empty_engine)
    else:
        command.upgrade(admin.alembic_config(), "head")
    res = admin.check()
    assert res.ok is True
    assert res.exit_code == 0
    assert res.current == "0022"
    assert res.pending == []


def test_check_unreachable_db_returns_exit_2(monkeypatch):
    # 존재하지 않는 호스트 → 연결 불가. 비밀값 노출 없이 exit 2.
    monkeypatch.setenv("ARG_DATABASE_URL", "postgresql+psycopg://arg:pw@127.0.0.1:1/nope")
    res = admin.check()
    assert res.ok is False
    assert res.exit_code == 2
    assert res.reachable is False
    assert "pw" not in res.target     # 비번 마스킹 확인


# ---------------------------------------------------------------- db upgrade (postgres 만: 실제 체인)
@pytest.mark.requires_postgres
def test_upgrade_then_check_passes_postgres(pg_url, monkeypatch):
    monkeypatch.setenv("ARG_DATABASE_URL", pg_url)
    eng = create_engine(pg_url)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
    eng.dispose()

    before = admin.check()
    assert before.exit_code == 1 and before.current is None

    res = admin.upgrade(to="head")
    assert res.ok is True, res.error
    assert res.revision_before is None
    assert res.revision_after == "0022"

    after = admin.check()
    assert after.ok is True and after.exit_code == 0

    # 멱등: 다시 올려도 성공, 리비전 변화 없음
    again = admin.upgrade(to="head")
    assert again.ok is True
    assert again.revision_before == "0022" and again.revision_after == "0022"


@pytest.mark.requires_postgres
def test_upgrade_output_has_no_password_postgres(pg_url, monkeypatch):
    monkeypatch.setenv("ARG_DATABASE_URL", pg_url)
    eng = create_engine(pg_url)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
    eng.dispose()
    res = admin.upgrade(to="head")
    # URL 의 비번이 '자격증명 위치'(user:pw@host)로 새지 않는다.
    # 주의: 비번이 user/dbname 과 우연히 겹칠 수 있으므로 단순 substring 이 아니라
    # 비번이 놓이는 자리(`:<pw>@`)가 없는지로 검사한다(거짓 양성 방지).
    from urllib.parse import urlsplit
    pw = urlsplit(pg_url).password
    if pw:
        assert f":{pw}@" not in res.output
        assert f":{pw}@" not in res.target
        # target 의 netloc 에 password 컴포넌트가 아예 없어야 한다
        assert urlsplit(res.target).password is None


def test_root_falls_back_to_cwd_when_installed_into_site_packages(tmp_path, monkeypatch):
    """Inside the image the package lives in site-packages and migrations/ sits in WORKDIR /app (#352)."""
    fake = tmp_path / "site-packages" / "arg" / "db" / "admin.py"
    fake.parent.mkdir(parents=True)
    fake.write_text("")
    (tmp_path / "app" / "migrations").mkdir(parents=True)
    monkeypatch.setattr(admin, "__file__", str(fake))
    monkeypatch.chdir(tmp_path / "app")
    assert admin._root() == tmp_path / "app"


def test_root_is_source_checkout_in_development():
    assert (admin._root() / "migrations").is_dir() and admin._root() == ROOT
