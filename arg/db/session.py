"""DB 연결. ARG_DATABASE_URL 환경변수(비밀값 포함 가능, 코드·로그에 쓰지 않는다)에서 읽는다.
예: postgresql+psycopg://arg:***@arg-postgres:5432/arg  (값은 Secret/환경변수로만 주입)"""
from __future__ import annotations

import os

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker


def database_url() -> str:
    url = os.environ.get("ARG_DATABASE_URL", "")
    if not url:
        raise RuntimeError("ARG_DATABASE_URL 이 설정되지 않았다(ARG 소유 PostgreSQL 연결 문자열이 필요하다)")
    return url


def make_engine(url: str | None = None, **kw) -> Engine:
    return create_engine(url or database_url(), pool_pre_ping=True, **kw)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
