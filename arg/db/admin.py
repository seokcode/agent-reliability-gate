"""DB 관리 헬퍼 (#111): alembic 리비전 조회, upgrade, 스키마 drift·head 검사.

CLI(`arg db ...`)가 쓰는 순수 로직을 여기 둔다(테스트하기 쉽게 CLI 와 분리).
설계 원칙:
- 연결 문자열은 `arg.db.session.database_url()`(= env ARG_DATABASE_URL)에서만 읽는다. 런타임 핫스왑 없음.
- 비밀값(DB URL/비번)을 로그·반환 문자열에 평문으로 넣지 않는다 — `safe_target()` 으로 호스트/DB명만 노출, 비번 마스킹.
- alembic 은 `alembic.config.Config` + `alembic.command`/`ScriptDirectory`/`MigrationContext` 로 프로그램적으로 다룬다.
"""
from __future__ import annotations

import dataclasses
import io
import pathlib
from urllib.parse import urlsplit, urlunsplit

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from .models import EXPECTED_TABLES
from .session import database_url, make_engine, normalize_url

def _root() -> pathlib.Path:
    """Source checkout root, or the working directory when the package is installed non-editable (image WORKDIR /app)."""
    src = pathlib.Path(__file__).resolve().parents[2]
    return src if (src / "migrations").is_dir() else pathlib.Path.cwd()


ROOT = _root()
ALEMBIC_INI = ROOT / "alembic.ini"
MIGRATIONS_DIR = ROOT / "migrations"

# alembic 이 자기 테이블용으로 만드는 것(스키마 drift 계산에서 제외)
_ALEMBIC_TABLES = {"alembic_version"}


def safe_target(url: str | None = None) -> str:
    """연결 대상을 비밀값 없이 사람이 읽을 수 있게. 비번·쿼리스트링은 노출하지 않는다.
    예: postgresql+psycopg://arg:secret@db:5432/arg  ->  postgresql+psycopg://arg@db:5432/arg"""
    raw = normalize_url(url) if url else database_url()
    try:
        parts = urlsplit(raw)
    except ValueError:
        return "<unparseable-url>"
    netloc = parts.hostname or ""
    if parts.username:
        netloc = f"{parts.username}@{netloc}"      # 비번은 뺀다
    if parts.port:
        netloc = f"{netloc}:{parts.port}"
    # 쿼리스트링(sslmode, password 등 포함 가능)은 전부 버린다
    return urlunsplit((parts.scheme, netloc, parts.path, "", ""))


def alembic_config(url: str | None = None) -> Config:
    """프로그램적 alembic 설정. script_location 을 절대경로로 고정(어느 cwd 에서 실행해도 동작)."""
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    # env.py 는 ARG_DATABASE_URL 에서만 URL 을 읽으므로 여기서 URL 을 주입하지 않는다(진실 단일화).
    return cfg


def head_revision() -> str | None:
    """마이그레이션 스크립트의 head 리비전 id(없으면 None)."""
    script = ScriptDirectory.from_config(alembic_config())
    return script.get_current_head()


def current_revision(engine: Engine) -> str | None:
    """DB 에 기록된 현재 alembic 리비전(미마이그레이션 DB 는 None)."""
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


@dataclasses.dataclass(frozen=True)
class Drift:
    """EXPECTED_TABLES 대비 실제 DB 테이블 차이."""
    actual: frozenset[str]
    missing: frozenset[str]   # 있어야 하는데 없음
    extra: frozenset[str]     # 예상에 없는 추가 테이블(alembic_version 은 제외)

    @property
    def ok(self) -> bool:
        return not self.missing and not self.extra


def table_drift(engine: Engine) -> Drift:
    """실제 DB 테이블 vs EXPECTED_TABLES. alembic_version 은 관리용이라 비교에서 뺀다."""
    actual = frozenset(inspect(engine).get_table_names()) - _ALEMBIC_TABLES
    expected = frozenset(EXPECTED_TABLES)
    return Drift(actual=actual, missing=expected - actual, extra=actual - expected)


@dataclasses.dataclass(frozen=True)
class CurrentStatus:
    target: str
    head: str | None
    current: str | None
    drift: Drift

    @property
    def at_head(self) -> bool:
        return self.current is not None and self.current == self.head


def status(engine: Engine | None = None, url: str | None = None) -> CurrentStatus:
    """`arg db current` 가 쓰는 종합 상태. engine 을 주면 그걸, 아니면 env URL 로 만든다."""
    eng = engine or make_engine(url)
    try:
        return CurrentStatus(
            target=safe_target(url),
            head=head_revision(),
            current=current_revision(eng),
            drift=table_drift(eng),
        )
    finally:
        if engine is None:
            eng.dispose()


@dataclasses.dataclass(frozen=True)
class UpgradeResult:
    ok: bool
    target: str
    revision_before: str | None
    revision_after: str | None
    output: str
    error: str | None = None


def upgrade(to: str = "head", url: str | None = None) -> UpgradeResult:
    """alembic upgrade 를 프로그램적으로 실행. env.py 가 ARG_DATABASE_URL 을 읽으므로 호출 전 환경이 설정돼 있어야 한다.
    실행 로그는 캡처해 UpgradeResult.output 에 담는다(사람이 읽을 수 있게)."""
    cfg = alembic_config(url)
    buf = io.StringIO()
    cfg.print_stdout = lambda text, *a: buf.write((text % a if a else text) + "\n")
    eng = make_engine(url)
    before = after = None
    try:
        before = current_revision(eng)
        command.upgrade(cfg, to)
        after = current_revision(eng)
        return UpgradeResult(ok=True, target=safe_target(url), revision_before=before,
                             revision_after=after, output=buf.getvalue().strip())
    except (SQLAlchemyError, Exception) as e:   # alembic 은 다양한 예외를 던진다; 메시지만 안전하게 전달
        return UpgradeResult(ok=False, target=safe_target(url), revision_before=before,
                             revision_after=after, output=buf.getvalue().strip(), error=str(e))
    finally:
        eng.dispose()


@dataclasses.dataclass(frozen=True)
class CheckResult:
    ok: bool
    exit_code: int   # 0=정상, 1=스키마 뒤처짐/drift, 2=연결 불가
    target: str
    reachable: bool
    head: str | None
    current: str | None
    pending: list[str]       # 아직 적용 안 된 리비전 id(현재→head)
    drift: Drift | None
    message: str


def _pending_revisions(current: str | None, head: str | None) -> list[str]:
    """현재 리비전에서 head 까지 아직 적용되지 않은 리비전 id 목록(오래된 → 최신 순)."""
    if head is None or current == head:
        return []
    script = ScriptDirectory.from_config(alembic_config())
    pend = []
    for rev in script.walk_revisions(base="base", head="heads"):
        if rev.revision == current:
            break
        pend.append(rev.revision)
    return list(reversed(pend))


def check(url: str | None = None) -> CheckResult:
    """`arg db check`: 연결 가능 + 스키마가 head 인지. CI/헬스체크용으로 exit code 를 정한다."""
    target = safe_target(url)
    try:
        eng = make_engine(url)
    except Exception as e:
        return CheckResult(ok=False, exit_code=2, target=target, reachable=False, head=None,
                           current=None, pending=[], drift=None, message=f"엔진 생성 실패: {e}")
    try:
        try:
            cur = current_revision(eng)
            reachable = True
        except SQLAlchemyError as e:
            return CheckResult(ok=False, exit_code=2, target=target, reachable=False, head=None,
                               current=None, pending=[], drift=None, message=f"DB 에 연결할 수 없다: {e}")
        head = head_revision()
        drift = table_drift(eng)
        if cur is None:
            return CheckResult(ok=False, exit_code=1, target=target, reachable=True, head=head, current=None,
                               pending=_pending_revisions(None, head), drift=drift,
                               message="DB 가 아직 마이그레이션되지 않았다(리비전 없음). `arg db upgrade` 를 실행하라.")
        if cur != head:
            pend = _pending_revisions(cur, head)
            return CheckResult(ok=False, exit_code=1, target=target, reachable=True, head=head, current=cur,
                               pending=pend, drift=drift,
                               message=f"스키마가 head 가 아니다(현재 {cur} → head {head}). 밀린 마이그레이션 {len(pend)}건. `arg db upgrade` 를 실행하라.")
        if not drift.ok:
            return CheckResult(ok=False, exit_code=1, target=target, reachable=True, head=head, current=cur,
                               pending=[], drift=drift,
                               message=f"리비전은 head 지만 테이블 drift 가 있다(누락 {sorted(drift.missing)}, 초과 {sorted(drift.extra)}).")
        return CheckResult(ok=True, exit_code=0, target=target, reachable=True, head=head, current=cur,
                           pending=[], drift=drift, message="정상: 연결 가능하고 스키마가 head 다.")
    finally:
        eng.dispose()
