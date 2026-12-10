"""ARG 소유 PostgreSQL 스키마(SQLAlchemy 2). 외부 게이트웨이·관측 도구의 저장소와 논리적으로 분리되어 있다.

저장 원칙
- 기본 키는 UUID, 모든 행에 created_at/updated_at(UTC).
- **프롬프트·응답 전문과 큰 파일은 행에 넣지 않는다.** 평가 상세는 artifact_uri(파일/object storage 경로)로만 가리키고,
  evaluation_runs.result_summary 에는 정규화 결과의 요약(지표 평균·표준편차·건수)만 둔다.
- 쓰기는 audit_log 에 actor·action·target 으로 남긴다(api 계층 책임).
"""
from __future__ import annotations

import datetime as dt
import enum
import uuid

from sqlalchemy import JSON, BigInteger, Boolean, CheckConstraint, DateTime, Enum, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func, text
from sqlalchemy import false as sa_false
from sqlalchemy import true as sa_true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# PostgreSQL 에서는 JSONB, 그 밖(단위 테스트의 SQLite 등)에서는 JSON
JsonType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


class Role(str, enum.Enum):
    viewer = "viewer"
    evaluator = "evaluator"
    approver = "approver"
    admin = "admin"


class RunStatus(str, enum.Enum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"
    timed_out = "timed_out"


class Executor(str, enum.Enum):
    local = "local"
    k8s = "k8s"
    ci = "ci"


class RunRef(str, enum.Enum):
    base = "base"
    head = "head"
    adhoc = "adhoc"


class Decision(str, enum.Enum):
    passed = "pass"
    warn = "warn"
    fail = "fail"
    not_ready = "not_ready"


class ScoreDataType(str, enum.Enum):
    numeric = "numeric"
    categorical = "categorical"
    boolean = "boolean"


class AnnotationStatus(str, enum.Enum):
    """영속 상태는 둘뿐이다(#56). '진행 중'은 저장하지 않고 locked_at+TTL 에서 파생한다(stale 방지, opus 리뷰)."""
    pending = "pending"
    completed = "completed"


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class Stamped:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, server_default=func.now())


# Fixed id of the seeded "default" organization (migration 0013). Projects created without an explicit org land here.
DEFAULT_ORG_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")
DEFAULT_ORG_SLUG = "default"


class TeamRole(str, enum.Enum):
    team_admin = "team_admin"
    member = "member"


class OrgRole(str, enum.Enum):
    org_admin = "org_admin"
    member = "member"


class ApiKeyOwnerType(str, enum.Enum):
    user = "user"
    team = "team"


class Organization(Stamped, Base):
    """Tenancy overlay (ADR-0001): organizations sit above projects without re-parenting them."""
    __tablename__ = "organizations"
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))


class Team(Stamped, Base):
    __tablename__ = "teams"
    __table_args__ = (UniqueConstraint("org_id", "slug"),)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    slug: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))


class OrgMember(Stamped, Base):
    """Organization membership keyed by subject (ADR-0002 amendment). Gates team-derived project access: a team_members
    row only counts when the same subject also has an org_members row in that team's organization."""
    __tablename__ = "org_members"
    __table_args__ = (UniqueConstraint("org_id", "subject"),)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    subject: Mapped[str] = mapped_column(String(200), index=True)
    role: Mapped[OrgRole] = mapped_column(Enum(OrgRole, name="org_role"))


class TeamMember(Stamped, Base):
    """Team membership keyed by subject (the token/user natural key). Used for derived project access only when role composition is on (ADR-0002 amendment)."""
    __tablename__ = "team_members"
    __table_args__ = (UniqueConstraint("team_id", "subject"),)
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), index=True)
    subject: Mapped[str] = mapped_column(String(200), index=True)
    role: Mapped[TeamRole] = mapped_column(Enum(TeamRole, name="team_role"))


class Project(Stamped, Base):
    __tablename__ = "projects"
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), index=True, default=DEFAULT_ORG_ID)
    team_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), index=True, nullable=True)
    # 프로젝트 월 예산(USD, #48). 비우면 예산 검사 없음. 클러스터 실행을 시작할 때 이번 달 사용액 + 실행 추정 비용과 비교한다
    monthly_budget_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    workspaces: Mapped[list["Workspace"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    members: Mapped[list["Member"]] = relationship(back_populates="project", cascade="all, delete-orphan")


class Workspace(Stamped, Base):
    __tablename__ = "workspaces"
    __table_args__ = (UniqueConstraint("project_id", "name"),)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    project: Mapped[Project] = relationship(back_populates="workspaces")


class Member(Stamped, Base):
    """프로젝트별 권한. subject 는 API 토큰 주체(또는 후속 OIDC sub)."""
    __tablename__ = "members"
    __table_args__ = (UniqueConstraint("project_id", "subject"),)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    subject: Mapped[str] = mapped_column(String(200))
    role: Mapped[Role] = mapped_column(Enum(Role, name="member_role"))
    project: Mapped[Project] = relationship(back_populates="members")


class MembershipInvitation(Stamped, Base):
    """이메일 기반 멤버 초대(#59). 관리자가 사람을 직접 DB insert 하지 않고, 초대 토큰을 발급 → 수락 시 `Member` 가 생긴다.

    보안·동작 원칙(architect 리뷰 반영):
    - 토큰은 평문을 생성 응답에서 1회만 노출하고 저장은 sha256 해시만 둔다(auth._hash, ApiKey 와 동일). 응답·로그에 해시·평문을 싣지 않는다.
    - 상태는 컬럼이 아니라 (accepted_at, revoked_at, expires_at) 에서 파생한다 — 만료는 '읽는 시점'에 판단(상태 저장 금지, stale 방지).
    - 활성 초대는 (project_id, email) 당 하나로 강제한다: accepted_at·revoked_at 둘 다 NULL 인 행에만 거는 부분 유니크 인덱스
      (ux_active_invitation). 만료된 pending 은 생성 핸들러가 revoke 후 재발급으로 흡수한다(부분 인덱스 술어에 now() 를 못 쓰므로).
    - 권한상승 차단: 초대로 부여하는 role 은 초대자 자신의 role 이하만 허용한다(approver 가 admin 을 초대하지 못한다).
    설계 참고(스키마만, 런타임 의존 없음): 관측·게이트웨이 계열 도구의 멤버십 초대 스키마.
    """
    __tablename__ = "membership_invitations"
    __table_args__ = (
        # 활성(미수락·미취소) 초대는 (project_id, email) 당 하나. 만료 판단은 생성 핸들러가 담당(부분 술어에 now() 불가).
        Index("ux_active_invitation", "project_id", "email", unique=True,
              sqlite_where=text("accepted_at IS NULL AND revoked_at IS NULL"),
              postgresql_where=text("accepted_at IS NULL AND revoked_at IS NULL")),
    )
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(320))                      # RFC 상한. 정규화(소문자·trim)해서 저장한다.
    role: Mapped[Role] = mapped_column(Enum(Role, name="member_role"))   # 부여할 권한(생성 시 초대자 role 상한 검증)
    invited_by: Mapped[str] = mapped_column(String(200))                 # 초대한 principal.subject(이력)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)   # sha256 hex, 평문 저장 금지
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_by: Mapped[str | None] = mapped_column(String(200), nullable=True)    # 수락한 principal.subject(초대 대상과 다를 수 있어 둘 다 남김)
    revoked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    project: Mapped[Project] = relationship()


class User(Stamped, Base):
    """사람 1급 엔터티. 현재 인증은 토큰 subject 뿐이라, 그 subject 뒤의 '누구'를 담을 자리가 없었다(#54).

    - `subject` 는 기존 토큰 인증(auth.py 의 Principal.subject)·`Member.subject` 와 호환되는 안정 식별자다.
    - 비밀번호는 저장하지 않는다. 자체 로그인은 보안 표면이 커서 OIDC 위임을 기본으로 두고,
      SSO 로 들어온 주체는 `Account` 로 바인딩한다(password 자체구현은 보류).
    - 기존 토큰/`Member` 흐름을 깨지 않는다. 이 테이블은 추가일 뿐 기존 조회 경로를 바꾸지 않는다.
    설계 참고: 관측·게이트웨이 계열 도구의 사용자 스키마를 벤치마킹했다(스키마만, 런타임 의존 없음 — ARG 자체 구현).
    """
    __tablename__ = "users"
    subject: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    email_normalized: Mapped[str | None] = mapped_column(String(320), unique=True, index=True, nullable=True)  # 소문자/trim, 로그인 조회·중복방지
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)   # scrypt 자기기술 문자열. 평문 저장 금지. 미설정=비번로그인 불가
    display_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    platform_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    # 임시 비밀번호로 만든 계정(부트스트랩 관리자 등)은 첫 로그인 뒤 비밀번호를 바꿔야 다른 기능을 쓸 수 있다(#313).
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    last_login_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sessions: Mapped[list["Session"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    accounts: Mapped[list["Account"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Session(Stamped, Base):
    """로그인 세션. 토큰 자체가 아니라 sha256 해시만 둔다(auth.py 의 토큰 저장 원칙과 동일).

    토큰 기반 인증을 유지하는 동안에는 비어 있을 수 있으나, OIDC/세션 쿠키 도입 시 이 테이블이 필요하다.
    설계 참고: 관측 도구의 세션 스키마(session_token/expires)를 벤치마킹(스키마만, ARG 자체 구현)."""
    __tablename__ = "sessions"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)   # sha256 hex, 평문 저장 금지
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    user: Mapped[User] = relationship(back_populates="sessions")


class Account(Stamped, Base):
    """외부 identity provider(OIDC/SSO) 계정 ↔ ARG User 바인딩. 같은 provider 안에서 외부 계정 id 는 유일하다.

    provider 의 client secret 등 비밀값은 여기 저장하지 않는다 — provider 설정은 환경변수/Secret 에만 둔다.
    설계 참고: 관측 도구의 외부 계정 연동 스키마, 게이트웨이 도구의 verified-subject(issuer/tenant/oid → user) 개념을 벤치마킹(ARG 자체 구현)."""
    __tablename__ = "accounts"
    __table_args__ = (UniqueConstraint("provider", "provider_account_id"),)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(80))
    provider_account_id: Mapped[str] = mapped_column(String(255))
    user: Mapped[User] = relationship(back_populates="accounts")


class ApiKey(Stamped, Base):
    """발급·만료·폐기·사용추적이 가능한 API 키(#60). 토큰 자체가 아니라 sha256(또는 pepper HMAC) 해시만 저장한다.

    기존 파일 기반 토큰(TokenFileBackend)과 **공존**한다(ChainAuthBackend). 보안 원칙(opus 리뷰 반영):
    - 전체 토큰은 생성 응답에서 1회만 노출, 저장은 해시만. token_hash 는 응답·로그에 절대 싣지 않는다.
    - DB 키는 `platform_admin` 을 부여하지 않는다(관리자 승격은 파일/명시 scope 로만).
    - 조회는 revoked_at IS NULL AND (expires_at IS NULL OR expires_at > now) 를 한 쿼리로 — not found/revoked/expired 를
      구분해 흘리지 않는다.
    설계 참고: 관측·게이트웨이 도구의 API 키/가상키 스키마를 벤치마킹(스키마만, 런타임 의존 없음 — ARG 자체 구현).
    """
    __tablename__ = "api_keys"
    __table_args__ = (CheckConstraint("owner_type = 'user' OR owner_id IS NOT NULL", name="ck_api_keys_team_owner_id"),)
    subject: Mapped[str] = mapped_column(String(200), index=True)        # 이 키가 인증하는 주체(= Principal.subject)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)   # sha256 hex(또는 pepper HMAC-sha256)
    display_suffix: Mapped[str] = mapped_column(String(8))               # 마스킹 표시용 끝 4자(비밀 아님)
    scope: Mapped[str] = mapped_column(String(40), default="project")    # 허용목록으로 검증
    created_by: Mapped[str] = mapped_column(String(200))
    last_used_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Owner mapping (#290). owner_id is polymorphic (users.id or teams.id), so no FK; the API validates it.
    owner_type: Mapped[ApiKeyOwnerType] = mapped_column(Enum(ApiKeyOwnerType, name="api_key_owner_type"),
                                                        default=ApiKeyOwnerType.user, server_default="user")
    owner_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True, index=True)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), index=True, default=DEFAULT_ORG_ID)


class ScoreConfig(Stamped, Base):
    """점수 스키마 정의(#55). 사람 검토·judge 점수가 숫자/범주/불리언 중 무엇이고 어떤 범위·허용값인지 규정한다.

    현재 review 점수는 프론트에서 0/1 로 하드코딩돼 있어 의미·범위를 서버가 검증하지 못했다. 이 테이블로 프로젝트마다
    척도를 정의하고 `validate_score()` 가 입력을 강제한다. 설계 참고(스키마만, 런타임 의존 없음): 관측 도구의 score 설정 스키마.
    - numeric: min_value/max_value 범위(둘 다 선택). categories 는 쓰지 않는다.
    - categorical: categories = [{"label": str, "value": ...}] 허용값 목록.
    - boolean: 0/1 또는 true/false.
    """
    __tablename__ = "score_configs"
    __table_args__ = (
        UniqueConstraint("project_id", "name"),
        CheckConstraint("min_value IS NULL OR max_value IS NULL OR min_value <= max_value",
                        name="ck_score_configs_min_le_max"),
    )
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    data_type: Mapped[ScoreDataType] = mapped_column(Enum(ScoreDataType, name="score_data_type"))
    min_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    categories: Mapped[list | None] = mapped_column(JsonType, nullable=True)   # [{"label","value"}]
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False)


class AnnotationQueue(Stamped, Base):
    """사람 검토 큐(#56). 검토 대상을 영속적으로 쌓아 여러 사람이 나눠 처리한다.

    런타임 의존 금지 — 관측 도구의 사람 검토 큐(annotation queue) 스키마만 참고, ARG 소유.
    score_config_ids 는 이 큐에서 매길 점수 척도(ScoreConfig) id 목록. 생성·수정 시 같은 project·비archived 를
    서버가 검증한다(다른 프로젝트 config 주입 방지). 담당자 목록은 별도 테이블로 두지 않는다 — 접근 권한의 원천은
    members 이며, 큐가 권한을 이중 관리하면 어긋날 수 있다.
    """
    __tablename__ = "annotation_queues"
    __table_args__ = (UniqueConstraint("project_id", "name"),)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    score_config_ids: Mapped[list | None] = mapped_column(JsonType, nullable=True)   # [uuid str]


class AnnotationQueueItem(Stamped, Base):
    """큐에 쌓인 검토 케이스 하나(#56). (queue, run, case) 로 유일.

    status 는 pending/completed 뿐. 잡은 사람은 locked_by/locked_at 로 표시하며 '진행 중'은 locked_at+TTL 로 파생한다.
    claim 은 원자적 조건부 UPDATE(compare-and-set)로 동시성 경쟁을 막는다 — 앱 레벨 read-then-write 금지(opus 리뷰).
    완료 시점에 큐의 score_config 로 점수를 검증한다(validate_score).
    """
    __tablename__ = "annotation_queue_items"
    __table_args__ = (UniqueConstraint("queue_id", "run_id", "case_id"),)
    queue_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("annotation_queues.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("evaluation_runs.id", ondelete="CASCADE"), index=True)
    case_id: Mapped[str] = mapped_column(String(200))
    status: Mapped[AnnotationStatus] = mapped_column(
        Enum(AnnotationStatus, name="annotation_status"), default=AnnotationStatus.pending, index=True)
    priority: Mapped[float | None] = mapped_column(Float, nullable=True)   # 생성 시 review.candidates 우선순위
    locked_by: Mapped[str | None] = mapped_column(String(200), nullable=True)   # 지금 잡고 있는 사람(배정 아님)
    locked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class Prompt(Stamped, Base):
    """프롬프트 레지스트리(#57). 버전별 불변 스냅샷 — 한 번 만든 버전은 수정하지 않고 새 버전을 만든다.

    설계 참고(스키마만, 런타임 의존 없음): 관측·게이트웨이 계열 도구의 프롬프트 레지스트리 스키마. body 는 프롬프트 본문(작은 텍스트라 행에 저장 — 대용량
    산출물은 artifact_uri 로 두는 모델 원칙의 의도된 예외, API 에서 길이 상한을 둔다). config 는 모델·온도 등 부가 설정.
    'production'/'latest' 같은 라벨은 이 행에 두지 않고 PromptLabel 로 분리한다(진실 단일화·동시성 유일성).
    """
    __tablename__ = "prompts"
    __table_args__ = (UniqueConstraint("project_id", "name", "version"),)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    version: Mapped[int] = mapped_column(Integer)                       # 같은 name 안에서 1,2,3…(생성 시 max+1)
    body: Mapped[str] = mapped_column(Text)                             # 프롬프트 본문(불변)
    config: Mapped[dict | None] = mapped_column(JsonType, nullable=True)   # {model, temperature, ...}
    tags: Mapped[list | None] = mapped_column(JsonType, nullable=True)     # 자유 태그(유일성 없음)
    created_by: Mapped[str | None] = mapped_column(String(200), nullable=True)


class PromptLabel(Stamped, Base):
    """프롬프트 라벨(#57): (project, name, label) → 특정 버전. 'production' 은 한 name 당 하나만(UC 로 DB 강제).

    라벨 이동(production 재지정)은 UPDATE 한 번이고 유일성은 DB 가 보장한다(앱 레벨 검증은 동시 요청에서 뚫린다).
    'latest' 는 저장하지 않고 max(version) 으로 계산한다. 'production' 지정/이동은 배포 전환이라 approver 권한 + 사유.
    """
    __tablename__ = "prompt_labels"
    __table_args__ = (UniqueConstraint("project_id", "name", "label"),)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))                      # Prompt.name(버전 묶음)을 가리킨다
    label: Mapped[str] = mapped_column(String(60))                      # production, staging, ...
    prompt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prompts.id", ondelete="CASCADE"), index=True)
    moved_by: Mapped[str | None] = mapped_column(String(200), nullable=True)


class Dataset(Stamped, Base):
    """평가 데이터셋 메타데이터. 케이스 본문은 source_uri 쪽(Git/파일/object storage)에 있고 행에는 지문만 둔다.

    버전관리(#58): 개별 케이스는 DatasetItem 으로 소프트 버전(valid_from/valid_to)으로 보존한다.
    - digest: 외부 파일 기준 지문(클라이언트 제공) — 승인·결정 매칭의 권위. 그대로 유지한다.
    - items_digest: DatasetItem 집합에서 재계산한 지문(현재 유효 아이템 기준). item 이 없으면 None.
    - approved_digest: 승인 시점의 digest 를 박아, item/데이터가 바뀌면 승인이 자동 무효가 되게 한다(변경 데이터 승인 우회 방지).
    """
    __tablename__ = "datasets"
    __table_args__ = (UniqueConstraint("project_id", "name", "version"),)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    version: Mapped[str] = mapped_column(String(64))
    digest: Mapped[str] = mapped_column(String(64))
    items_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)   # DatasetItem 집합 재계산 지문(#58)
    n_cases: Mapped[int] = mapped_column(Integer)
    source_uri: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    approved_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    approved_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)   # 승인 당시 digest(#58, 변경 시 승인 무효 파생)
    approval_evidence: Mapped[str | None] = mapped_column(Text, nullable=True)   # 승인·보정 근거 링크


class DatasetItem(Stamped, Base):
    """데이터셋 케이스 1건의 소프트 버전 행(#58). 수정은 기존 행의 valid_to 를 찍고 새 행을 추가한다(append-only).

    - item_key: 케이스의 논리 식별자(파일 내 case id). (dataset_id, item_key) 중 valid_to IS NULL 인 행이 '현재 유효' 1건.
    - 본문 저장 원칙: input/expected_output 은 작은 입력·참조·지문만(아이템당 64KB 상한은 API 가 강제). 큰 본문은 dataset.source_uri 로.
    - 삭제는 valid_to 만 찍는다(별도 is_deleted 없음 — 모순 상태 방지).
    설계 참고(스키마만, 런타임 의존 없음): 관측·게이트웨이 계열 도구의 데이터셋 아이템 소프트 버전 스키마.
    """
    __tablename__ = "dataset_items"
    __table_args__ = (
        Index("ux_current_dataset_item", "dataset_id", "item_key", unique=True,
              sqlite_where=text("valid_to IS NULL"), postgresql_where=text("valid_to IS NULL")),
    )
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    item_key: Mapped[str] = mapped_column(String(200))
    input: Mapped[dict] = mapped_column(JsonType)
    expected_output: Mapped[dict | None] = mapped_column(JsonType, nullable=True)
    meta: Mapped[dict | None] = mapped_column(JsonType, nullable=True)   # SQLAlchemy 예약어 metadata 회피
    valid_from: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, server_default=func.now())
    valid_to: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(200), nullable=True)


class Policy(Stamped, Base):
    """release 정책 버전. spec 은 policies/*.yaml 과 같은 구조(Git 이 원본, 여기에는 사본·참조)."""
    __tablename__ = "policies"
    __table_args__ = (UniqueConstraint("project_id", "name", "version"),)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    version: Mapped[int] = mapped_column(Integer)
    spec: Mapped[dict] = mapped_column(JsonType)
    git_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    thresholds_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    thresholds_approved_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    thresholds_approved_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EvaluationRun(Stamped, Base):
    __tablename__ = "evaluation_runs"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("datasets.id"), nullable=True)
    dataset_digest_snapshot: Mapped[str | None] = mapped_column(String(64), nullable=True)   # run 시점 데이터셋 지문 고정(#58, 재현성)
    policy_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("policies.id"), nullable=True)
    ref: Mapped[RunRef] = mapped_column(Enum(RunRef, name="run_ref"), default=RunRef.adhoc)
    model: Mapped[str] = mapped_column(String(120))
    prompt_id: Mapped[str] = mapped_column(String(120))                # 표시용 라벨(하위호환; 레지스트리 연결 시 name@vN)
    prompt_version_id: Mapped[uuid.UUID | None] = mapped_column(        # 레지스트리 버전 스냅샷(#57, nullable 하위호환)
        ForeignKey("prompts.id"), nullable=True)
    repeats: Mapped[int] = mapped_column(Integer, default=3)
    judge: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[RunStatus] = mapped_column(Enum(RunStatus, name="run_status"), default=RunStatus.queued, index=True)
    executor: Mapped[Executor] = mapped_column(Enum(Executor, name="run_executor"), default=Executor.local)
    job_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    external: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))   # CI 가 돌리고 결과만 올리는 실행(실행기 호출 없음)
    requested_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # 실행을 요청한 API 키(#24). 세션·파일 토큰으로 요청했으면 비어 있다. 키를 지워도 실행 기록은 남는다
    api_key_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("api_keys.id", ondelete="SET NULL"), nullable=True, index=True)
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    result_summary: Mapped[dict | None] = mapped_column(JsonType, nullable=True)   # 정규화 결과 요약만
    artifact_uri: Mapped[str | None] = mapped_column(Text, nullable=True)           # 상세 결과 파일 위치
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class Comparison(Stamped, Base):
    __tablename__ = "comparisons"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    base_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("evaluation_runs.id"))
    head_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("evaluation_runs.id"))
    result: Mapped[dict] = mapped_column(JsonType)   # compare.compare() 출력(케이스 상세는 요약 수준)


class ReleaseDecision(Stamped, Base):
    __tablename__ = "release_decisions"
    comparison_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("comparisons.id", ondelete="CASCADE"), index=True)
    policy_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("policies.id"), nullable=True)
    decision: Mapped[Decision] = mapped_column(Enum(Decision, name="release_decision"))
    reasons: Mapped[list] = mapped_column(JsonType)
    decided_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    overridden_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    override_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 결정 당시 정책 mode(#328): enforce | observe. observe 의 decision 은 실제 결정이고 종료 코드만 비차단이다
    mode: Mapped[str] = mapped_column(String(10), default="enforce", server_default="enforce")
    # 결정 부가 정보(#329·#335·#337, D1): requires_approval, improvement, judge_reliability, 해석된 정책 지문·상속 사슬·평가 템플릿.
    # 결정 값을 바꾸지 않는 표시·기준 기록이다. 예전 행은 null
    detail: Mapped[dict | None] = mapped_column(JsonType, nullable=True)
    overridden_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)     # 승인(override) 시각(#336 승인 대기 시간)
    # 사람이 나중에 붙이는 판정 결과(#183): correct / false_positive(막았는데 문제없던 변경) / false_negative(통과했는데 회귀였다)
    outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)
    outcome_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    outcome_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    outcome_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditLog(Stamped, Base):
    """모든 쓰기 요청의 기록. detail 에는 프롬프트·응답 본문이나 비밀값을 넣지 않는다."""
    __tablename__ = "audit_log"
    project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(120))
    target_type: Mapped[str] = mapped_column(String(80))
    target_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    detail: Mapped[dict | None] = mapped_column(JsonType, nullable=True)


class GithubInstallation(Stamped, Base):
    """ARG GitHub App 설치(계획서 4절). 설치 저장소의 데이터를 프로젝트로 나누기 위한 연결이다. 토큰·비공개 키는 저장하지 않는다."""
    __tablename__ = "github_installations"
    installation_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    account_login: Mapped[str] = mapped_column(String(200))
    project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    suspended: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())


class GithubDelivery(Stamped, Base):
    """처리한 웹훅 전달(X-GitHub-Delivery). 같은 값은 한 번만 처리한다."""
    __tablename__ = "github_deliveries"
    delivery_id: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    event: Mapped[str] = mapped_column(String(60))
    outcome: Mapped[str] = mapped_column(String(60))


class GithubFailure(Stamped, Base):
    """워크플로 실패 job 한 건의 수집·분류 결과. log_masked 는 비밀값을 가린 뒤 잘라 둔 실패 구간이다(GitHub 보관 기간이 미확인이라 복사)."""
    __tablename__ = "github_failures"
    __table_args__ = (UniqueConstraint("run_id", "job_id", name="uq_github_failure_run_job"),)
    installation_id: Mapped[int] = mapped_column(BigInteger, index=True)
    project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    repo_full_name: Mapped[str] = mapped_column(String(300), index=True)
    pr_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    run_id: Mapped[int] = mapped_column(BigInteger)
    job_id: Mapped[int] = mapped_column(BigInteger)
    job_name: Mapped[str] = mapped_column(String(300))
    head_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    label: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status: Mapped[str] = mapped_column(String(20))              # ok | not_classified | model_check_failed
    classification: Mapped[dict | None] = mapped_column(JsonType, nullable=True)   # 근거 줄, 경로, 사유, 판정 단계(비밀값 없음)
    human_review_needed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    log_masked: Mapped[str | None] = mapped_column(Text, nullable=True)
    comment_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class HumanAnswer(Stamped, Base):
    """사람이 확정한 기준 답(계획 5.3, 2-5). 같은 (프로젝트, 로그 지문, 노드 지문)은 한 번만 묻고 재사용한다. 노드 지문이 바뀌면 그 노드를 지나는 답만 무효가 된다.
    로그 원문은 저장하지 않는다(지문만). 트리를 쓰지 않는 단답형은 node_digest 를 빈 문자열로 둔다."""
    __tablename__ = "human_answers"
    __table_args__ = (UniqueConstraint("project_id", "log_digest", "node_digest", name="uq_human_answer_key"),)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    log_digest: Mapped[str] = mapped_column(String(64))
    node_digest: Mapped[str] = mapped_column(String(64), default="", server_default="")
    answer: Mapped[str] = mapped_column(String(80))
    answered_by: Mapped[str] = mapped_column(String(200))
    # 검토 기록(#336): 왜 사람에게 왔나(사유 문장·원인 코드), 큐에 들어온 시각·답한 시각, 사람에게 오기 전 ARG(모델) 답.
    # 사람이 남긴 사유(reason)는 검토 근거이고, 로그 원문은 여전히 저장하지 않는다. 예전 행은 null
    route_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    cause: Mapped[str | None] = mapped_column(String(30), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    model_answer: Mapped[str | None] = mapped_column(String(80), nullable=True)
    queued_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    answered_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LlmProvider(Stamped, Base):
    """모델 제공사 연결(이슈 #324). API 키는 `arg/secretbox.py` 로 암호화한 값만 저장한다(평문·복호화 값은 어디에도 두지 않는다).
    models_cache 는 마지막 연결 테스트에서 조회한 호출 가능 모델 ID 목록이다(허용·차단 패턴 적용 후)."""
    __tablename__ = "llm_providers"
    name: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(30))                      # openai | upstage | anthropic | openai_compatible
    base_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    secret_ciphertext: Mapped[str] = mapped_column(Text)
    key_fingerprint: Mapped[str] = mapped_column(String(16))           # 평문 sha256 앞 8자(키가 바뀌었는지 구분용)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())
    allow_patterns: Mapped[list] = mapped_column(JsonType, default=list)
    deny_patterns: Mapped[list] = mapped_column(JsonType, default=list)
    models_cache: Mapped[list | None] = mapped_column(JsonType, nullable=True)
    last_test_status: Mapped[str | None] = mapped_column(String(20), nullable=True)      # ok | error
    last_test_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    last_test_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str] = mapped_column(String(200))


class LlmModelRole(Stamped, Base):
    """용도별 모델 지정(cross_judge, main_judge, default_agent). 교차 판정 모델은 다음 실행부터 적용된다(재배포 없음)."""
    __tablename__ = "llm_model_roles"
    role: Mapped[str] = mapped_column(String(30), unique=True)
    model_id: Mapped[str] = mapped_column(String(200))
    provider_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("llm_providers.id", ondelete="SET NULL"), nullable=True)
    updated_by: Mapped[str] = mapped_column(String(200))


class NotificationChannel(Stamped, Base):
    """Webhook notification channel (#323). The webhook URL is a secret: only the `arg/secretbox.py` ciphertext, a masked
    prefix and a short fingerprint are stored. `events` is the list of subscribed event types."""
    __tablename__ = "notification_channels"
    name: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(30))                      # slack | discord | google_chat
    secret_ciphertext: Mapped[str] = mapped_column(Text)
    url_masked: Mapped[str] = mapped_column(String(200))
    url_fingerprint: Mapped[str] = mapped_column(String(16))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())
    events: Mapped[list] = mapped_column(JsonType, default=list)
    last_delivery_status: Mapped[str | None] = mapped_column(String(20), nullable=True)      # ok | error
    last_delivery_http: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_delivery_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    last_delivery_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str] = mapped_column(String(200))


class NotificationDelivery(Stamped, Base):
    """Outbox row: one event for one channel. Written in the caller's transaction, sent later by the background worker."""
    __tablename__ = "notification_outbox"
    __table_args__ = (Index("ix_notification_outbox_due", "status", "next_attempt_at"),
                      Index("ix_notification_outbox_dedup", "channel_id", "dedup_key"))
    channel_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("notification_channels.id", ondelete="CASCADE"))
    event: Mapped[str] = mapped_column(String(60))
    dedup_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    payload: Mapped[dict] = mapped_column(JsonType)
    status: Mapped[str] = mapped_column(String(10), default="pending", server_default="pending")   # pending | sent | failed | cancelled
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    next_attempt_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


EXPECTED_TABLES = {"organizations", "org_members", "teams", "team_members", "projects", "workspaces", "members", "membership_invitations", "users", "sessions", "accounts", "api_keys",
                   "score_configs", "annotation_queues", "annotation_queue_items", "prompts", "prompt_labels",
                   "datasets", "dataset_items", "policies", "evaluation_runs", "comparisons", "release_decisions", "audit_log",
                   "github_installations", "github_deliveries", "github_failures", "human_answers",
                   "llm_providers", "llm_model_roles", "notification_channels", "notification_outbox"}
