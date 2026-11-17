"""부트스트랩 관리자 CLI(#114): create-admin 의 멱등·비이메일 식별자·비번 소스.

- --if-not-exists: 이미 있으면 비번 미변경(멱등). 재배포 안전성의 핵심.
- --password-env: 비번을 환경변수로(argv 노출 금지). bootstrap Job 경로.
- 식별자는 이메일 형식이 아니어도 로그인·저장된다.
sqlite + (가능하면) PostgreSQL 양쪽에서 돈다.
"""
from __future__ import annotations

import pathlib

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.pool import StaticPool

from arg.cli import main
from arg.db.models import Base, User
from arg.api import passwords as pw

ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
def db_url(request, tmp_path, monkeypatch):
    """create-admin 이 쓸 ARG_DATABASE_URL. sqlite 는 파일, postgres 는 실제 URL."""
    import os
    pgurl = os.environ.get("ARG_TEST_DATABASE_URL")
    if request.param == "postgres":
        if not pgurl:
            pytest.skip("UNVERIFIED: ARG_TEST_DATABASE_URL 없음")
        eng = create_engine(pgurl)
        with eng.begin() as c:
            c.execute(text("DROP SCHEMA public CASCADE")); c.execute(text("CREATE SCHEMA public"))
        Base.metadata.create_all(eng); eng.dispose()
        monkeypatch.setenv("ARG_DATABASE_URL", pgurl)
        return pgurl
    url = f"sqlite:///{tmp_path}/b.db"
    eng = create_engine(url); Base.metadata.create_all(eng); eng.dispose()
    monkeypatch.setenv("ARG_DATABASE_URL", url)
    return url


PARAMS = ["sqlite", pytest.param("postgres", marks=pytest.mark.requires_postgres)]


def _users(url):
    eng = create_engine(url)
    with eng.connect() as c:
        rows = c.execute(select(User.email_normalized, User.subject, User.password_hash, User.platform_admin)).all()
    eng.dispose()
    return rows


@pytest.mark.parametrize("db_url", PARAMS, indirect=True)
def test_password_env_and_non_email_identifier(db_url, monkeypatch):
    monkeypatch.setenv("ARG_BOOTSTRAP_PASSWORD", "s3cret-bootstrap-pw")
    rc = main(["user", "create-admin", "--email", "admin", "--password-env", "ARG_BOOTSTRAP_PASSWORD"])
    assert rc == 0
    rows = _users(db_url)
    assert len(rows) == 1
    assert rows[0][0] == "admin" and rows[0][3] is True          # 비이메일 식별자 저장, platform_admin
    assert pw.verify_password("s3cret-bootstrap-pw", rows[0][2])  # 비번 검증 통과


@pytest.mark.parametrize("db_url", PARAMS, indirect=True)
def test_if_not_exists_is_idempotent(db_url, monkeypatch):
    monkeypatch.setenv("ARG_BOOTSTRAP_PASSWORD", "first-password-xx")
    assert main(["user", "create-admin", "--email", "admin", "--password-env", "ARG_BOOTSTRAP_PASSWORD", "--if-not-exists"]) == 0
    first_hash = _users(db_url)[0][2]
    # 두 번째 호출(다른 비번) → 멱등, 비번 바뀌지 않아야
    monkeypatch.setenv("ARG_BOOTSTRAP_PASSWORD", "second-password-yy")
    assert main(["user", "create-admin", "--email", "admin", "--password-env", "ARG_BOOTSTRAP_PASSWORD", "--if-not-exists"]) == 0
    rows = _users(db_url)
    assert len(rows) == 1 and rows[0][2] == first_hash            # 계정 1개, 비번 불변
    assert pw.verify_password("first-password-xx", rows[0][2])    # 최초 비번 유지


@pytest.mark.parametrize("db_url", PARAMS, indirect=True)
def test_without_if_not_exists_rejects_duplicate(db_url, monkeypatch):
    monkeypatch.setenv("ARG_BOOTSTRAP_PASSWORD", "pw-abcdefgh")
    assert main(["user", "create-admin", "--email", "admin", "--password-env", "ARG_BOOTSTRAP_PASSWORD"]) == 0
    # --if-not-exists 없이 재생성 → 거부(비0)
    assert main(["user", "create-admin", "--email", "admin", "--password-env", "ARG_BOOTSTRAP_PASSWORD"]) == 1


@pytest.mark.parametrize("db_url", PARAMS, indirect=True)
def test_password_env_missing_fails(db_url, monkeypatch):
    monkeypatch.delenv("ARG_BOOTSTRAP_PASSWORD", raising=False)
    assert main(["user", "create-admin", "--email", "admin", "--password-env", "ARG_BOOTSTRAP_PASSWORD"]) == 1
    assert _users(db_url) == []


@pytest.mark.parametrize("db_url", PARAMS, indirect=True)
def test_short_password_rejected(db_url, monkeypatch):
    monkeypatch.setenv("ARG_BOOTSTRAP_PASSWORD", "short")   # < MIN_PASSWORD_CHARS
    assert main(["user", "create-admin", "--email", "admin", "--password-env", "ARG_BOOTSTRAP_PASSWORD"]) == 1
    assert _users(db_url) == []


def _audits(url, action="user.bootstrap"):
    from arg.db.models import AuditLog
    eng = create_engine(url)
    with eng.connect() as c:
        rows = c.execute(select(AuditLog.actor, AuditLog.target_type, AuditLog.target_id, AuditLog.detail)
                         .where(AuditLog.action == action)).all()
    eng.dispose()
    return rows


@pytest.mark.parametrize("db_url", PARAMS, indirect=True)
def test_create_admin_writes_system_audit_row_without_secrets(db_url, monkeypatch):
    monkeypatch.setenv("ARG_BOOTSTRAP_PASSWORD", "s3cret-bootstrap-pw")
    assert main(["user", "create-admin", "--email", "Admin", "--password-env", "ARG_BOOTSTRAP_PASSWORD"]) == 0
    rows = _audits(db_url)
    assert len(rows) == 1
    actor, target_type, target_id, detail = rows[0]
    assert actor == "system" and target_type == "user" and target_id
    assert detail == {"subject": "Admin", "identifier": "admin", "must_change_password": False}   # #313: 강제 여부만 추가, 비밀번호는 없다
    assert "s3cret-bootstrap-pw" not in str(rows)


@pytest.mark.parametrize("db_url", PARAMS, indirect=True)
def test_idempotent_rerun_does_not_add_a_second_audit_row(db_url, monkeypatch):
    monkeypatch.setenv("ARG_BOOTSTRAP_PASSWORD", "first-password-xx")
    args = ["user", "create-admin", "--email", "admin", "--password-env", "ARG_BOOTSTRAP_PASSWORD", "--if-not-exists"]
    assert main(args) == 0 and main(args) == 0
    assert len(_audits(db_url)) == 1


@pytest.mark.parametrize("db_url", PARAMS, indirect=True)
def test_only_if_no_admin_creates_first_admin_and_allows_same_identifier_rerun(db_url, monkeypatch):
    monkeypatch.setenv("ARG_BOOTSTRAP_PASSWORD", "first-password-xx")
    args = ["user", "create-admin", "--email", "admin", "--password-env", "ARG_BOOTSTRAP_PASSWORD",
            "--if-not-exists", "--only-if-no-admin"]
    assert main(args) == 0
    assert main(args) == 0                       # same identifier: idempotent, not refused
    assert [r[0] for r in _users(db_url)] == ["admin"] and len(_audits(db_url)) == 1


@pytest.mark.parametrize("db_url", PARAMS, indirect=True)
def test_only_if_no_admin_refuses_new_identifier_when_an_admin_exists(db_url, monkeypatch, capsys):
    monkeypatch.setenv("ARG_BOOTSTRAP_PASSWORD", "first-password-xx")
    assert main(["user", "create-admin", "--email", "admin", "--password-env", "ARG_BOOTSTRAP_PASSWORD"]) == 0
    capsys.readouterr()
    rc = main(["user", "create-admin", "--email", "second", "--password-env", "ARG_BOOTSTRAP_PASSWORD",
               "--if-not-exists", "--only-if-no-admin"])
    assert rc == 1
    assert "--only-if-no-admin" in capsys.readouterr().err
    assert [r[0] for r in _users(db_url)] == ["admin"] and len(_audits(db_url)) == 1


@pytest.mark.parametrize("db_url", PARAMS, indirect=True)
def test_only_if_no_admin_ignores_non_admin_users(db_url, monkeypatch):
    eng = create_engine(db_url)
    with eng.begin() as c:
        c.execute(User.__table__.insert().values(id=__import__("uuid").uuid4(), subject="plain", platform_admin=False))
    eng.dispose()
    monkeypatch.setenv("ARG_BOOTSTRAP_PASSWORD", "first-password-xx")
    assert main(["user", "create-admin", "--email", "admin", "--password-env", "ARG_BOOTSTRAP_PASSWORD", "--only-if-no-admin"]) == 0


def _must_change(url):
    eng = create_engine(url)
    with eng.connect() as c:
        rows = c.execute(select(User.must_change_password)).all()
    eng.dispose()
    return [r[0] for r in rows]


@pytest.mark.parametrize("db_url", PARAMS, indirect=True)
def test_must_change_password_flag(db_url, monkeypatch, capsys):
    """#313: 임시 비밀번호 계정은 첫 로그인 뒤 변경을 강제한다. 플래그가 없으면 기존 동작(강제 안 함)."""
    monkeypatch.setenv("ARG_BOOTSTRAP_PASSWORD", "s3cret-bootstrap-pw")
    assert main(["user", "create-admin", "--email", "plain", "--password-env", "ARG_BOOTSTRAP_PASSWORD"]) == 0
    assert _must_change(db_url) == [False]


@pytest.mark.parametrize("db_url", PARAMS, indirect=True)
def test_require_password_change_flag(db_url, monkeypatch, capsys):
    monkeypatch.setenv("ARG_BOOTSTRAP_PASSWORD", "s3cret-bootstrap-pw")
    assert main(["user", "create-admin", "--email", "admin", "--password-env", "ARG_BOOTSTRAP_PASSWORD",
                 "--require-password-change"]) == 0
    assert _must_change(db_url) == [True]
    assert "비밀번호 변경 필수" in capsys.readouterr().out
    # 감사 기록에도 표시된다(값은 넣지 않는다)
    rows = _audits(db_url)
    assert rows and "s3cret-bootstrap-pw" not in repr(rows)


@pytest.mark.parametrize("db_url", PARAMS, indirect=True)
def test_random_password_implies_forced_change(db_url, capsys):
    assert main(["user", "create-admin", "--email", "admin", "--random"]) == 0
    assert _must_change(db_url) == [True]
