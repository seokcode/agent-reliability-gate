"""요청 본문 스키마(pydantic). 응답은 라우트에서 dict 로 직렬화한다."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

SLUG = r"^[a-z0-9][a-z0-9-]{1,62}$"


class ProjectIn(BaseModel):
    slug: str = Field(pattern=SLUG)
    name: str = Field(min_length=1, max_length=200)


class MemberIn(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    role: Literal["viewer", "evaluator", "approver", "admin"]


class DatasetIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    version: str = Field(min_length=1, max_length=64)
    digest: str = Field(min_length=4, max_length=64)
    n_cases: int = Field(ge=1)
    source_uri: str | None = None


class ApprovalIn(BaseModel):
    evidence: str = Field(min_length=3, max_length=2000, description="승인·보정 근거(링크나 문서). 비워 둘 수 없다")


class PolicyIn(BaseModel):
    spec: dict[str, Any]
    git_ref: str | None = None


class RunIn(BaseModel):
    dataset_id: str
    ref: Literal["base", "head", "adhoc"] = "adhoc"
    model: str = Field(min_length=1, max_length=120)
    prompt_id: str = Field(min_length=1, max_length=120)
    repeats: int = Field(default=3, ge=1, le=10)
    judge: str | None = None
    policy_id: str | None = None


class RunResultIn(BaseModel):
    status: Literal["succeeded", "failed"]
    result: dict[str, Any] | None = None     # 정규화 결과(arg-result 스키마). 응답 본문(output)은 서버가 버린다
    artifact_uri: str | None = None
    error: str | None = Field(default=None, max_length=2000)


class ComparisonIn(BaseModel):
    base_run_id: str
    head_run_id: str


class DecisionIn(BaseModel):
    policy_id: str


class OverrideIn(BaseModel):
    reason: str = Field(min_length=10, max_length=2000)

    @field_validator("reason")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("사유를 비워 둘 수 없다")
        return v


class ReviewIn(BaseModel):
    score: float = Field(ge=0.0, le=1.0)
    note: str | None = Field(default=None, max_length=1000)
