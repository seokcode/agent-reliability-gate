"""ARG 소유 PostgreSQL 스키마(SQLAlchemy 2). LiteLLM·Langfuse 저장소와 논리적으로 분리되어 있다.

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

from sqlalchemy import JSON, Boolean, DateTime, Enum, ForeignKey, Integer, String, Text, UniqueConstraint, func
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


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class Stamped:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, server_default=func.now())


class Project(Stamped, Base):
    __tablename__ = "projects"
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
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


class Dataset(Stamped, Base):
    """평가 데이터셋 메타데이터. 케이스 본문은 source_uri 쪽(Git/파일/object storage)에 있고 행에는 지문만 둔다."""
    __tablename__ = "datasets"
    __table_args__ = (UniqueConstraint("project_id", "name", "version"),)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    version: Mapped[str] = mapped_column(String(64))
    digest: Mapped[str] = mapped_column(String(64))
    n_cases: Mapped[int] = mapped_column(Integer)
    source_uri: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    approved_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    approved_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approval_evidence: Mapped[str | None] = mapped_column(Text, nullable=True)   # 승인·보정 근거 링크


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
    policy_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("policies.id"), nullable=True)
    ref: Mapped[RunRef] = mapped_column(Enum(RunRef, name="run_ref"), default=RunRef.adhoc)
    model: Mapped[str] = mapped_column(String(120))
    prompt_id: Mapped[str] = mapped_column(String(120))
    repeats: Mapped[int] = mapped_column(Integer, default=3)
    judge: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[RunStatus] = mapped_column(Enum(RunStatus, name="run_status"), default=RunStatus.queued, index=True)
    executor: Mapped[Executor] = mapped_column(Enum(Executor, name="run_executor"), default=Executor.local)
    job_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    requested_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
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


class AuditLog(Stamped, Base):
    """모든 쓰기 요청의 기록. detail 에는 프롬프트·응답 본문이나 비밀값을 넣지 않는다."""
    __tablename__ = "audit_log"
    project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(120))
    target_type: Mapped[str] = mapped_column(String(80))
    target_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    detail: Mapped[dict | None] = mapped_column(JsonType, nullable=True)


EXPECTED_TABLES = {"projects", "workspaces", "members", "datasets", "policies", "evaluation_runs",
                   "comparisons", "release_decisions", "audit_log"}
