"""연결 문자열 정규화: 인프라 Secret 의 표준 postgresql:// 형식을 psycopg 3 드라이버로 연결할 수 있어야 한다."""
import pytest

from arg.db import session as dbs


@pytest.mark.parametrize("raw,want", [
    ("postgresql://u:p@arg-postgres.arg-data.svc.cluster.local:5432/arg?sslmode=disable",
     "postgresql+psycopg://u:p@arg-postgres.arg-data.svc.cluster.local:5432/arg?sslmode=disable"),
    ("postgres://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
    ("postgresql+psycopg://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
    ("sqlite://", "sqlite://"),
])
def test_normalize_url(raw, want):
    assert dbs.normalize_url(raw) == want


def test_database_url_reads_env_and_normalizes(monkeypatch):
    monkeypatch.setenv("ARG_DATABASE_URL", "postgresql://u:p@h/db")
    assert dbs.database_url() == "postgresql+psycopg://u:p@h/db"
    monkeypatch.delenv("ARG_DATABASE_URL")
    with pytest.raises(RuntimeError, match="ARG_DATABASE_URL"):
        dbs.database_url()


def test_engine_uses_psycopg_driver_for_plain_url():
    eng = dbs.make_engine("postgresql://u:p@127.0.0.1:1/db")
    assert eng.dialect.driver == "psycopg"
    eng.dispose()
