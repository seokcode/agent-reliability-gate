"""DB 연결. ARG_DATABASE_URL 환경변수(비밀값 포함 가능, 코드·로그에 쓰지 않는다)에서 읽는다.
예: postgresql+psycopg://arg:***@arg-postgres:5432/arg  (값은 Secret/환경변수로만 주입)"""
from __future__ import annotations

import os

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker


def normalize_url(url: str) -> str:
    """`postgresql://` / `postgres://` 로 시작하는 표준 연결 문자열을 psycopg 3 드라이버 형식으로 바꾼다.
    인프라가 만든 Secret(arg-data/arg-db-credentials)의 DATABASE_URL 이 `postgresql://...` 형식이라, 그대로 쓰면
    SQLAlchemy 가 설치되지 않은 psycopg2 를 찾다가 실패한다. 이미 드라이버가 지정된 URL(`postgresql+psycopg://`)과
    다른 DB(SQLite)는 건드리지 않는다. 값은 로그에 남기지 않는다."""
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def database_url() -> str:
    url = os.environ.get("ARG_DATABASE_URL", "")
    if not url:
        raise RuntimeError("ARG_DATABASE_URL 이 설정되지 않았다(ARG 소유 PostgreSQL 연결 문자열이 필요하다)")
    return normalize_url(url)


def make_engine(url: str | None = None, **kw) -> Engine:
    return create_engine(normalize_url(url) if url else database_url(), pool_pre_ping=True, **kw)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
