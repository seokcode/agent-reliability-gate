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


class InvitationIn(BaseModel):
    """멤버 초대 생성(#59). email 로 초대하고 수락 시 Member 가 생긴다. 토큰 평문은 생성 응답에서 1회만 노출된다."""
    email: str = Field(min_length=3, max_length=320, description="초대할 사람의 이메일(소문자·trim 으로 정규화 저장)")
    role: Literal["viewer", "evaluator", "approver", "admin"]
    expires_in_days: int = Field(default=7, ge=1, le=90, description="초대 만료일수")


class InvitationAcceptIn(BaseModel):
    """초대 수락. 토큰 평문은 URL 쿼리가 아니라 본문으로 받는다(로그 유출 방지)."""
    token: str = Field(min_length=10, max_length=200)


class DatasetIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    version: str = Field(min_length=1, max_length=64)
    digest: str = Field(min_length=4, max_length=64)
    n_cases: int = Field(ge=1)
    source_uri: str | None = None


class DatasetItemIn(BaseModel):
    """데이터셋 아이템 upsert(#58). input/expected_output 은 작은 입력·참조만(큰 본문은 source_uri). 아이템당 64KB 상한."""
    item_key: str = Field(min_length=1, max_length=200)
    input: dict = Field(description="케이스 입력(작은 구조화 데이터). 큰 본문은 dataset.source_uri 로")
    expected_output: dict | None = None
    meta: dict | None = None


class ApprovalIn(BaseModel):
    evidence: str = Field(min_length=3, max_length=2000, description="승인·보정 근거(링크나 문서). 비워 둘 수 없다")


class BudgetIn(BaseModel):
    """프로젝트 월 예산(#48). null 이면 예산 없음."""
    monthly_budget_usd: float | None = Field(default=None, ge=0, le=1_000_000)
    reason: str = Field(min_length=3, max_length=500, description="설정 근거(감사 기록에 남는다)")


class ApiKeyIn(BaseModel):
    """API 키 발급 요청(#60). subject 는 선택 — 비관리자는 생략(자기 자신)만 허용된다."""
    name: str = Field(min_length=1, max_length=80, description="키 식별용 메모(비밀 아님)")
    subject: str | None = Field(default=None, max_length=200, description="관리자만 지정 가능. 생략 시 호출자 자신")
    scope: Literal["project"] = "project"
    expires_in_days: int | None = Field(default=None, ge=1, le=3650, description="만료일수. 생략 시 무기한")
    owner_type: Literal["user", "team"] = Field(default="user", description="키 소유자 종류(#290). 기본은 발급 대상 사용자")
    owner_id: str | None = Field(default=None, max_length=64, description="team 이면 필수(팀 id). user 이면 생략")
    project: str | None = Field(default=None, max_length=64, description="team 소유 키의 기준 프로젝트 slug. owner_type=team 이면 필수")


class PolicyIn(BaseModel):
    spec: dict[str, Any]
    git_ref: str | None = None


class PolicyCheckIn(BaseModel):
    spec: dict[str, Any] | None = None
    yaml: str | None = Field(default=None, max_length=200_000)


class RunIn(BaseModel):
    dataset_id: str
    ref: Literal["base", "head", "adhoc"] = "adhoc"
    model: str = Field(min_length=1, max_length=120)
    prompt_id: str = Field(min_length=1, max_length=120)
    repeats: int = Field(default=3, ge=1, le=10)
    judge: str | None = None
    policy_id: str | None = None
    # False: CI 가 이미 평가를 돌렸고 결과만 올린다. 실행기(k8s Job 등)를 부르지 않고 실행 레코드만 만든다(결과는 /result 로)
    execute: bool = True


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


class OutcomeIn(BaseModel):
    """사람이 붙이는 판정 결과(#183). 나중에 알게 된 사실로 고칠 수 있다(마지막 값과 감사 기록이 남는다)."""
    outcome: Literal["correct", "false_positive", "false_negative"]
    note: str = Field(min_length=3, max_length=1000, description="근거(어떤 사실로 오탐/미탐인지 알았나)")


class OverrideIn(BaseModel):
    reason: str = Field(min_length=10, max_length=2000)

    @field_validator("reason")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("사유를 비워 둘 수 없다")
        return v


class ScoreConfigIn(BaseModel):
    """점수 척도 정의 생성(#55). data_type 에 맞는 필드만 의미가 있다 — 서버가 조합을 검증한다.

    - numeric: min_value/max_value(선택). categories 는 무시.
    - categorical: categories=[{"label","value"}] 1개 이상.
    - boolean: 추가 필드 없음.
    """
    name: str = Field(min_length=1, max_length=120)
    data_type: Literal["numeric", "categorical", "boolean"]
    min_value: float | None = None
    max_value: float | None = None
    categories: list[dict[str, Any]] | None = None
    description: str | None = Field(default=None, max_length=2000)

    @field_validator("categories")
    @classmethod
    def _categories_shape(cls, v):
        if v is None:
            return v
        for c in v:
            if not isinstance(c, dict) or "label" not in c or "value" not in c:
                raise ValueError("categories 의 각 항목은 label 과 value 를 가져야 한다")
        return v


class ReviewIn(BaseModel):
    score: float = Field(ge=0.0, le=1.0)
    note: str | None = Field(default=None, max_length=1000)


# ----------------------------------------------------------------------------- 사람 검토 큐 (#56)
class AnnotationQueueIn(BaseModel):
    """검토 큐 생성·수정. score_config_ids 는 서버가 같은 project·비archived 로 검증한다."""
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    score_config_ids: list[str] = Field(default_factory=list, max_length=50)


class QueuePopulateIn(BaseModel):
    run_id: str
    top: float | None = Field(default=None, gt=0.0, le=1.0, description="상위 비율. 생략 시 정책 기본값")


class QueueCompleteIn(BaseModel):
    """큐 아이템 완료. 점수는 큐의 score_config 로 검증한다.

    config_id 가 있으면 그 척도로 score_value 를 검증하고, 없으면(큐에 config 미설정) 0..1 숫자로 받는다.
    """
    config_id: str | None = None
    score_value: Any = None
    note: str | None = Field(default=None, max_length=1000)


# ----------------------------------------------------------------------------- 프롬프트 레지스트리 (#57)
class PromptIn(BaseModel):
    """프롬프트 버전 생성. version 은 서버가 매긴다(같은 name 의 max+1). body 는 불변 본문(길이 상한으로 신뢰 경계)."""
    name: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=65536)   # 64KB 상한(모델 원칙의 의도된 예외)
    config: dict[str, Any] | None = None
    tags: list[str] | None = Field(default=None, max_length=50)


class PromptLabelIn(BaseModel):
    """라벨 지정/이동: (name, label) → 특정 prompt 버전. 'production' 은 approver 권한 + 사유가 필요하다."""
    label: str = Field(min_length=1, max_length=60, pattern=r"^[a-z][a-z0-9_-]{0,59}$")
    prompt_id: str
    evidence: str | None = Field(default=None, max_length=2000)   # production 이동 시 필수(라우트에서 강제)
