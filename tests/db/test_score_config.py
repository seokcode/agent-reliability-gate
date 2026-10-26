"""ScoreConfig 모델 + validate_score (#55).

SQLite(in-memory)로 ORM 제약을, 순수 함수로 검증 로직을 본다. PostgreSQL 마이그레이션 라운드트립과
모델↔마이그레이션 drift 는 test_migrations.py 가 EXPECTED_TABLES 로 자동 검증한다.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as OrmSession

from arg.db.models import Base, Project, ScoreConfig, ScoreDataType
from arg.db.scores import validate_score


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with OrmSession(engine) as s:
        p = Project(slug="p", name="P")
        s.add(p)
        s.commit()
        s.project_id = p.id   # type: ignore[attr-defined]
        yield s


def _cfg(dt, **kw):
    return ScoreConfig(project_id=kw.pop("project_id"), name=kw.pop("name", "quality"), data_type=dt, **kw)


# ---- 모델 제약 ----

def test_name_unique_per_project(session):
    pid = session.project_id
    session.add(_cfg(ScoreDataType.boolean, project_id=pid, name="dup"))
    session.commit()
    session.add(_cfg(ScoreDataType.boolean, project_id=pid, name="dup"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_is_archived_defaults_false(session):
    c = _cfg(ScoreDataType.numeric, project_id=session.project_id, min_value=0, max_value=1)
    session.add(c)
    session.commit()
    assert c.is_archived is False


# ---- validate_score: numeric ----

@pytest.mark.parametrize("value", [0, 0.5, 1, "0.75"])
def test_numeric_within_range_ok(value):
    c = ScoreConfig(data_type=ScoreDataType.numeric, min_value=0, max_value=1, is_archived=False)
    validate_score(c, value)   # no raise


@pytest.mark.parametrize("value", [-0.1, 1.1, 2])
def test_numeric_out_of_range_raises(value):
    c = ScoreConfig(data_type=ScoreDataType.numeric, min_value=0, max_value=1, is_archived=False)
    with pytest.raises(ValueError):
        validate_score(c, value)


def test_numeric_open_bounds():
    c = ScoreConfig(data_type=ScoreDataType.numeric, min_value=None, max_value=None, is_archived=False)
    validate_score(c, 1e9)
    validate_score(c, -1e9)


@pytest.mark.parametrize("bad", ["abc", None, True, [1], float("inf"), float("nan")])
def test_numeric_rejects_non_finite_or_bool(bad):
    c = ScoreConfig(data_type=ScoreDataType.numeric, min_value=None, max_value=None, is_archived=False)
    with pytest.raises(ValueError):
        validate_score(c, bad)


# ---- validate_score: categorical ----

def test_categorical_allowed_and_rejected():
    c = ScoreConfig(data_type=ScoreDataType.categorical, is_archived=False,
                    categories=[{"label": "Good", "value": "good"}, {"label": "Bad", "value": "bad"}])
    validate_score(c, "good")
    with pytest.raises(ValueError):
        validate_score(c, "meh")


def test_categorical_without_categories_raises():
    c = ScoreConfig(data_type=ScoreDataType.categorical, is_archived=False, categories=None)
    with pytest.raises(ValueError):
        validate_score(c, "good")


# ---- validate_score: boolean ----

@pytest.mark.parametrize("value", [0, 1, True, False, "true", "false", "0", "1"])
def test_boolean_accepts(value):
    c = ScoreConfig(data_type=ScoreDataType.boolean, is_archived=False)
    validate_score(c, value)


@pytest.mark.parametrize("value", ["yes", 2, 0.5, None])
def test_boolean_rejects(value):
    c = ScoreConfig(data_type=ScoreDataType.boolean, is_archived=False)
    with pytest.raises(ValueError):
        validate_score(c, value)


# ---- archived ----

def test_archived_config_rejects_any_value():
    c = ScoreConfig(data_type=ScoreDataType.boolean, is_archived=True)
    with pytest.raises(ValueError):
        validate_score(c, 1)
