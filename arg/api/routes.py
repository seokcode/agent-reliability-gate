"""ARG API v1 라우트. 모든 쓰기는 audit_log 에 남고, 프로젝트 경계는 deps.project_access 가 지킨다.
upstream(LiteLLM·Langfuse·DeepEval)은 app.state 의 adapter 로만 접근한다."""
from __future__ import annotations

import copy
import os
import datetime as dt
import json
import secrets
import uuid

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import compare as cp
from .. import human_queue as hq
from .. import notify
from .. import versions as ver
from .. import policy as pol
from .. import review as rv
from . import observability as obs
from ..db.models import (AnnotationQueue, AnnotationQueueItem, AnnotationStatus, AuditLog, Comparison, Dataset, DatasetItem,
                         Decision, EvaluationRun, Executor, Member, MembershipInvitation, Policy, Project, Prompt, PromptLabel,
                         ReleaseDecision, Role, RunRef, RunStatus, ScoreConfig, ScoreDataType)
from ..db.scores import validate_score
from ..db.tenancy import ensure_default_org
from ..db.dataset_items import compute_items_digest
from ..executor import RunRequest
from . import audit, policy_catalog
from .auth import _ensure_aware, _hash, generate_token, has_role
from .deps import Ctx, get_db, get_principal, project_access
from .results import slim
from .rolecomp import accessible_projects_clause, effective_accessors
from .schemas import (AnnotationQueueIn, ApiKeyIn, ApprovalIn, BudgetIn, ComparisonIn, DatasetIn, DatasetItemIn, DecisionIn,
                      InvitationAcceptIn, InvitationIn, MemberIn, OutcomeIn, OverrideIn, PolicyCheckIn, PolicyIn, ProjectIn, PromptIn, PromptLabelIn,
                      QueueCompleteIn, QueuePopulateIn, ReviewIn, RunIn, RunResultIn, ScoreConfigIn)

router = APIRouter(prefix="/v1")
TERMINAL = {RunStatus.succeeded, RunStatus.failed, RunStatus.cancelled, RunStatus.timed_out}


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _iso(x):
    return x.isoformat() if x else None


def _uuid(value: str, what: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise HTTPException(422, f"{what} 가 UUID 형식이 아니다")


def _get(db: Session, model, id_: uuid.UUID, project: Project, what: str):
    obj = db.get(model, id_)
    if obj is None or getattr(obj, "project_id", project.id) != project.id:
        raise HTTPException(404, f"{what} 를 찾을 수 없다")
    return obj


# ----------------------------------------------------------------------------- 직렬화
def project_out(p: Project) -> dict:
    return {"id": str(p.id), "slug": p.slug, "name": p.name, "created_at": _iso(p.created_at), "monthly_budget_usd": p.monthly_budget_usd,
            "org_id": str(p.org_id), "team_id": str(p.team_id) if p.team_id else None}


def _effective_digest(d: Dataset) -> str:
    """현재 데이터셋의 권위 지문. item 레이어가 있으면 items_digest, 없으면 외부 파일 digest."""
    return d.items_digest or d.digest


def dataset_out(d: Dataset) -> dict:
    # approved_valid: 승인 당시 지문과 현재 지문이 같을 때만 '유효 승인'. 데이터가 바뀌면 재승인 필요(승인 우회 방지, #58).
    approved_valid = bool(d.approved and d.approved_digest and d.approved_digest == _effective_digest(d))
    return {"id": str(d.id), "name": d.name, "version": d.version, "digest": d.digest, "n_cases": d.n_cases,
            "items_digest": d.items_digest, "source_uri": d.source_uri,
            "approved": d.approved, "approved_valid": approved_valid,
            "approved_by": d.approved_by, "approved_at": _iso(d.approved_at), "approval_evidence": d.approval_evidence}


def policy_out(p: Policy) -> dict:
    return {"id": str(p.id), "name": p.name, "version": p.version, "git_ref": p.git_ref, "spec": p.spec,
            "thresholds_approved": p.thresholds_approved, "thresholds_approved_by": p.thresholds_approved_by,
            "thresholds_approved_at": _iso(p.thresholds_approved_at)}


def _run_prompt(r: EvaluationRun) -> dict:
    name, version = ver.split_ref(r.prompt_id)
    linked = r.prompt_version_id is not None
    return {"ref": r.prompt_id, "name": name, "version": version if linked else None, "prompt_version_id": str(r.prompt_version_id) if linked else None,
            "linked": linked}


def run_out(r: EvaluationRun, with_result: bool = False) -> dict:
    out = {"id": str(r.id), "ref": r.ref.value, "model": r.model, "prompt_id": r.prompt_id, "repeats": r.repeats, "judge": r.judge,
           "status": r.status.value, "executor": r.executor.value, "external": r.external, "job_name": r.job_name, "dataset_id": str(r.dataset_id) if r.dataset_id else None,
           "requested_by": r.requested_by, "started_at": _iso(r.started_at), "finished_at": _iso(r.finished_at),
           "artifact_uri": r.artifact_uri, "error": r.error,
           "summary": (r.result_summary or {}).get("summary") if r.result_summary else None,
           # 프롬프트 저장소 버전과의 연결(prompt_id 는 저장소 버전이면 name@vN). 연결이 없으면 linked=false(파일 이름으로 실행, 버전 정보 없음)
           "prompt": _run_prompt(r),
           # 에이전트·판정·교차 판정 모델의 요청 이름과 응답 식별자, 프롬프트 버전(결과가 올라온 뒤에만 있다. 예전 결과는 status=no_record)
           "versions": ver.summarize(r.result_summary) if isinstance(r.result_summary, dict) and "run" in r.result_summary else None}
    if with_result:
        out["result"] = r.result_summary
    return out


def _approval_wait_seconds(d: ReleaseDecision) -> int | None:
    """결정이 난 때부터 승인(override)까지 걸린 시간(#329). 승인 전이면 None. SQLite 는 시간대를 돌려주지 않아 UTC 로 본다."""
    if not d.overridden_at or not d.created_at:
        return None
    start, end = (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc) for t in (d.created_at, d.overridden_at))
    return max(0, int((end - start).total_seconds()))


def decision_out(d: ReleaseDecision) -> dict:
    return {"id": str(d.id), "comparison_id": str(d.comparison_id), "decision": d.decision.value, "reasons": d.reasons,
            "mode": d.mode, "decided_by": d.decided_by, "overridden_by": d.overridden_by, "override_reason": d.override_reason,
            "overridden_at": _iso(d.overridden_at), "approval_wait_seconds": _approval_wait_seconds(d), "requires_approval": bool((d.detail or {}).get("requires_approval")),
            "improvement": (d.detail or {}).get("improvement"), "judge_reliability": (d.detail or {}).get("judge_reliability"),
            "policy": (d.detail or {}).get("policy"),
            "effective_decision": "pass" if d.overridden_by else d.decision.value, "created_at": _iso(d.created_at),
            "outcome": d.outcome, "outcome_by": d.outcome_by, "outcome_note": d.outcome_note, "outcome_at": _iso(d.outcome_at)}


# ----------------------------------------------------------------------------- 상태 확인
@router.get("/status", tags=["meta"])
def status(request: Request):
    s = request.app.state
    return {"service": "arg-api", "executor": s.executor.name,
            "model_gateway": {"configured": s.model_gateway.configured}, "trace_store": {"configured": s.trace_store.configured}}


# ----------------------------------------------------------------------------- 프로젝트·멤버
@router.post("/projects", status_code=201, tags=["projects"])
def create_project(body: ProjectIn, principal=Depends(get_principal), db: Session = Depends(get_db)):
    if not principal.platform_admin:
        raise HTTPException(403, "프로젝트 생성에는 플랫폼 관리자 권한이 필요하다")
    if db.scalar(select(Project).where(Project.slug == body.slug)):
        raise HTTPException(409, "같은 slug 의 프로젝트가 이미 있다")
    p = Project(slug=body.slug, name=body.name, org_id=ensure_default_org(db))
    db.add(p)
    db.flush()
    db.add(Member(project_id=p.id, subject=principal.subject, role=Role.admin))
    audit.record(db, principal.subject, "project.create", "project", p.id, p.id, {"slug": p.slug})
    db.commit()
    return project_out(p)


@router.get("/projects", tags=["projects"])
def list_projects(principal=Depends(get_principal), db: Session = Depends(get_db)):
    q = select(Project).order_by(Project.slug)
    if not principal.platform_admin:
        q = q.where(accessible_projects_clause(principal))      # same rules as project_access (listing == access)
    return [project_out(p) for p in db.scalars(q)]


@router.get("/projects/{slug}", tags=["projects"])
def get_project(ctx: Ctx = Depends(project_access(Role.viewer))):
    return {**project_out(ctx.project), "my_role": ctx.role.value, "role_source": ctx.role_source}


@router.put("/projects/{slug}/budget", tags=["projects"])
def set_budget(body: BudgetIn, ctx: Ctx = Depends(project_access(Role.admin))):
    """프로젝트 월 예산 설정·해제(#48). 클러스터 실행 시작 전에 이번 달 사용액 + 추정 비용과 비교한다. 매월 1일(UTC) 새 기간."""
    old = ctx.project.monthly_budget_usd
    ctx.project.monthly_budget_usd = body.monthly_budget_usd
    audit.record(ctx.db, ctx.principal.subject, "project.budget", "project", ctx.project.id, ctx.project.id,
                 {"old": old, "new": body.monthly_budget_usd, "reason": body.reason})
    ctx.db.commit()
    return project_out(ctx.project)


@router.get("/projects/{slug}/budget", tags=["projects"])
def get_budget(ctx: Ctx = Depends(project_access(Role.viewer))):
    """이번 달 예산 사용 현황(읽기 전용)."""
    from .. import project_budget as pb
    spent, unknown = _month_spend(ctx)
    return {"monthly_budget_usd": ctx.project.monthly_budget_usd, "period_start": _iso(pb.month_start(_now())),
            "spent_usd": round(spent, 6), "unknown_cost_runs": unknown,
            "note": "에이전트 + 판정 비용(측정 또는 설정 단가 추정). 진행 중인 클러스터 실행은 추정치로 포함. 외부(CI) 실행은 제외"}


@router.get("/projects/{slug}/members", tags=["projects"])
def list_members(ctx: Ctx = Depends(project_access(Role.admin))):
    return [{"subject": m.subject, "role": m.role.value} for m in ctx.db.scalars(select(Member).where(Member.project_id == ctx.project.id))]


@router.get("/projects/{slug}/access", tags=["projects"])
def list_access(ctx: Ctx = Depends(project_access(Role.admin))):
    """Effective accessors (explicit members plus org/team-derived roles) and why each has access. Project admins only."""
    from .rolecomp import composition_enabled
    return {"composition": "on" if composition_enabled() else "off", "accessors": effective_accessors(ctx.db, ctx.project)}


@router.post("/projects/{slug}/members", status_code=201, tags=["projects"])
def add_member(body: MemberIn, ctx: Ctx = Depends(project_access(Role.admin))):
    m = ctx.db.scalar(select(Member).where(Member.project_id == ctx.project.id, Member.subject == body.subject))
    if m:
        m.role = Role(body.role)
    else:
        ctx.db.add(Member(project_id=ctx.project.id, subject=body.subject, role=Role(body.role)))
    audit.record(ctx.db, ctx.principal.subject, "member.set", "member", body.subject, ctx.project.id, {"role": body.role})
    ctx.db.commit()
    return {"subject": body.subject, "role": body.role}


# ----------------------------------------------------------------------------- 데이터셋
@router.get("/projects/{slug}/datasets", tags=["datasets"])
def list_datasets(ctx: Ctx = Depends(project_access(Role.viewer))):
    return [dataset_out(d) for d in ctx.db.scalars(select(Dataset).where(Dataset.project_id == ctx.project.id).order_by(Dataset.name, Dataset.version))]


@router.post("/projects/{slug}/datasets", status_code=201, tags=["datasets"])
def create_dataset(body: DatasetIn, ctx: Ctx = Depends(project_access(Role.evaluator))):
    if ctx.db.scalar(select(Dataset).where(Dataset.project_id == ctx.project.id, Dataset.name == body.name, Dataset.version == body.version)):
        raise HTTPException(409, "같은 이름·버전의 데이터셋이 이미 있다(새 버전을 올려야 한다)")
    d = Dataset(project_id=ctx.project.id, name=body.name, version=body.version, digest=body.digest, n_cases=body.n_cases,
                source_uri=body.source_uri, approved=False)
    ctx.db.add(d)
    ctx.db.flush()
    audit.record(ctx.db, ctx.principal.subject, "dataset.create", "dataset", d.id, ctx.project.id, {"name": d.name, "version": d.version, "digest": d.digest})
    ctx.db.commit()
    return dataset_out(d)


@router.post("/projects/{slug}/datasets/{dataset_id}/approve", tags=["datasets"])
def approve_dataset(dataset_id: str, body: ApprovalIn, ctx: Ctx = Depends(project_access(Role.approver))):
    d = _get(ctx.db, Dataset, _uuid(dataset_id, "dataset_id"), ctx.project, "데이터셋")
    d.approved, d.approved_by, d.approved_at, d.approval_evidence = True, ctx.principal.subject, _now(), body.evidence
    d.approved_digest = _effective_digest(d)   # 승인 당시 지문 고정(이후 데이터가 바뀌면 approved_valid=False, #58)
    audit.record(ctx.db, ctx.principal.subject, "dataset.approve", "dataset", d.id, ctx.project.id, {"digest": d.approved_digest, "evidence": body.evidence})
    ctx.db.commit()
    return dataset_out(d)


# ----------------------------------------------------------------------------- 데이터셋 아이템 (소프트 버전, #58)
_ITEM_MAX_BYTES = 64 * 1024   # 아이템당 본문 상한(프롬프트 레지스트리와 동일 기준)


def _dataset_item_out(it: DatasetItem) -> dict:
    return {"item_key": it.item_key, "input": it.input, "expected_output": it.expected_output,
            "meta": it.meta, "valid_from": _iso(it.valid_from)}


def _current_items(db, dataset_id):
    return list(db.scalars(select(DatasetItem).where(DatasetItem.dataset_id == dataset_id, DatasetItem.valid_to.is_(None))
                           .order_by(DatasetItem.item_key)))


def _recompute_items_digest(db, d: Dataset) -> None:
    """현재 유효 아이템으로 items_digest·n_cases 를 다시 계산해 Dataset 에 반영한다."""
    items = _current_items(db, d.id)
    if items:
        d.items_digest = compute_items_digest(
            [{"item_key": it.item_key, "input": it.input, "expected_output": it.expected_output} for it in items])
        d.n_cases = len(items)
    else:
        d.items_digest = None   # 아이템 레이어 미사용(기존 digest 유지)


@router.get("/projects/{slug}/datasets/{dataset_id}/items", tags=["datasets"])
def list_dataset_items(dataset_id: str, ctx: Ctx = Depends(project_access(Role.viewer))):
    d = _get(ctx.db, Dataset, _uuid(dataset_id, "dataset_id"), ctx.project, "데이터셋")
    return {"dataset_id": str(d.id), "items_digest": d.items_digest,
            "items": [_dataset_item_out(it) for it in _current_items(ctx.db, d.id)]}


_EXPORT_MAX_BYTES = 50 * 1024 * 1024     # Job 의 데이터셋 상한과 같다


@router.get("/projects/{slug}/datasets/{dataset_id}/export.jsonl", tags=["datasets"])
def export_dataset_items(dataset_id: str, ctx: Ctx = Depends(project_access(Role.viewer))):
    """현재 유효 아이템을 평가 케이스 JSONL 로 내보낸다(외부 source_uri 없이 클러스터 Job 이 데이터셋을 읽는 경로).
    한 줄 = {"id": item_key, **input, **expected_output}. 순서는 meta.position(없으면 item_key) — 내용 지문이 원본 파일과 같아야 Job 이 받아들인다."""
    d = _get(ctx.db, Dataset, _uuid(dataset_id, "dataset_id"), ctx.project, "데이터셋")
    items = _current_items(ctx.db, d.id)
    if not items:
        raise HTTPException(404, "내보낼 아이템이 없다(아이템을 올리거나 source_uri 를 쓴다)")
    pos = lambda it: ((it.meta or {}).get("position") if type((it.meta or {}).get("position")) is int else 10 ** 9, it.item_key)
    # id 는 항상 item_key(입력에 'id' 가 있어도 덮어쓰지 못한다)
    lines = [json.dumps({**(it.input or {}), **(it.expected_output or {}), "id": it.item_key}, ensure_ascii=False) for it in sorted(items, key=pos)]
    if sum(len(l.encode("utf-8")) + 1 for l in lines) > _EXPORT_MAX_BYTES:
        raise HTTPException(413, "내보낼 데이터셋이 너무 크다(최대 50MB). source_uri 로 둔다")
    return Response("\n".join(lines) + "\n", media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})


@router.put("/projects/{slug}/datasets/{dataset_id}/items/{item_key}", tags=["datasets"])
def upsert_dataset_item(dataset_id: str, item_key: str, body: DatasetItemIn, ctx: Ctx = Depends(project_access(Role.evaluator))):
    """아이템 추가/수정(append-only). 같은 item_key 의 현재 유효 행이 있으면 valid_to 를 찍고 새 행을 추가한다.

    item_key 는 경로와 본문이 일치해야 한다. 본문 크기는 64KB 로 제한(초과 시 조용히 자르지 않고 422)."""
    if body.item_key != item_key:
        raise HTTPException(422, "경로의 item_key 와 본문의 item_key 가 다르다")
    size = len(json.dumps({"input": body.input, "expected_output": body.expected_output, "meta": body.meta}, ensure_ascii=False).encode("utf-8"))
    if size > _ITEM_MAX_BYTES:
        raise HTTPException(422, f"아이템이 너무 크다({size} bytes > {_ITEM_MAX_BYTES}). 큰 본문은 dataset.source_uri 로 둔다")
    d = _get(ctx.db, Dataset, _uuid(dataset_id, "dataset_id"), ctx.project, "데이터셋")
    now = _now()
    cur = ctx.db.scalar(select(DatasetItem).where(
        DatasetItem.dataset_id == d.id, DatasetItem.item_key == item_key, DatasetItem.valid_to.is_(None)))
    if cur is not None:
        cur.valid_to = now   # 기존 유효 행을 닫는다(이력 보존)
    ctx.db.add(DatasetItem(dataset_id=d.id, item_key=item_key, input=body.input,
                           expected_output=body.expected_output, meta=body.meta,
                           valid_from=now, created_by=ctx.principal.subject))
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "아이템 쓰기가 충돌했다(동시 수정)")
    _recompute_items_digest(ctx.db, d)
    audit.record(ctx.db, ctx.principal.subject, "dataset.item.upsert", "dataset", d.id, ctx.project.id,
                 {"item_key": item_key, "items_digest": d.items_digest})
    ctx.db.commit()
    return {"item_key": item_key, "items_digest": d.items_digest, "n_cases": d.n_cases}


@router.delete("/projects/{slug}/datasets/{dataset_id}/items/{item_key}", tags=["datasets"])
def delete_dataset_item(dataset_id: str, item_key: str, ctx: Ctx = Depends(project_access(Role.evaluator))):
    """소프트 삭제: 현재 유효 행의 valid_to 를 찍는다(행을 지우지 않는다 — 이력 보존)."""
    d = _get(ctx.db, Dataset, _uuid(dataset_id, "dataset_id"), ctx.project, "데이터셋")
    cur = ctx.db.scalar(select(DatasetItem).where(
        DatasetItem.dataset_id == d.id, DatasetItem.item_key == item_key, DatasetItem.valid_to.is_(None)))
    if cur is None:
        raise HTTPException(404, "현재 유효한 아이템을 찾을 수 없다")
    cur.valid_to = _now()
    _recompute_items_digest(ctx.db, d)
    audit.record(ctx.db, ctx.principal.subject, "dataset.item.delete", "dataset", d.id, ctx.project.id,
                 {"item_key": item_key, "items_digest": d.items_digest})
    ctx.db.commit()
    return {"item_key": item_key, "items_digest": d.items_digest, "n_cases": d.n_cases}


# ----------------------------------------------------------------------------- 정책
@router.get("/projects/{slug}/policies", tags=["policies"])
def list_policies(ctx: Ctx = Depends(project_access(Role.viewer))):
    return [policy_out(p) for p in ctx.db.scalars(select(Policy).where(Policy.project_id == ctx.project.id).order_by(Policy.name, Policy.version))]


@router.post("/projects/{slug}/policies", status_code=201, tags=["policies"])
def create_policy(body: PolicyIn, ctx: Ctx = Depends(project_access(Role.evaluator))):
    try:
        loaded = pol.load(body.spec)
    except pol.PolicyError as e:
        raise HTTPException(422, f"정책이 올바르지 않다: {e}")
    version = (ctx.db.scalar(select(func.max(Policy.version)).where(Policy.project_id == ctx.project.id, Policy.name == loaded.name)) or 0) + 1
    spec = copy.deepcopy(body.spec)
    p = Policy(project_id=ctx.project.id, name=loaded.name, version=version, spec=spec, git_ref=body.git_ref, thresholds_approved=False)
    ctx.db.add(p)
    ctx.db.flush()
    audit.record(ctx.db, ctx.principal.subject, "policy.create", "policy", p.id, ctx.project.id, {"name": p.name, "version": version})
    ctx.db.commit()
    return policy_out(p)


@router.get("/projects/{slug}/policy-catalog", tags=["policies"])
def get_policy_catalog(ctx: Ctx = Depends(project_access(Role.viewer))):
    return policy_catalog.catalog()


@router.post("/projects/{slug}/policy-check", tags=["policies"])
def check_policy(body: PolicyCheckIn, ctx: Ctx = Depends(project_access(Role.evaluator))):
    """저장하지 않고 검증만 한다(정책 작성 화면, YAML 파일 올리기)."""
    if (body.spec is None) == (body.yaml is None):
        raise HTTPException(422, "spec 과 yaml 중 하나만 보낸다")
    return policy_catalog.check_spec(body.spec, body.yaml)


@router.post("/projects/{slug}/policies/{policy_id}/approve-thresholds", tags=["policies"])
def approve_thresholds(policy_id: str, body: ApprovalIn, ctx: Ctx = Depends(project_access(Role.approver))):
    p = _get(ctx.db, Policy, _uuid(policy_id, "policy_id"), ctx.project, "정책")
    _load_stored(p.spec)              # 결정 때 거절될 정책은 승인하지 않는다
    p.thresholds_approved, p.thresholds_approved_by, p.thresholds_approved_at = True, ctx.principal.subject, _now()
    audit.record(ctx.db, ctx.principal.subject, "policy.approve_thresholds", "policy", p.id, ctx.project.id, {"evidence": body.evidence})
    ctx.db.commit()
    return policy_out(p)


# ----------------------------------------------------------------------------- 평가 실행
def _aware(t: dt.datetime | None) -> dt.datetime | None:
    return t if t is None or t.tzinfo else t.replace(tzinfo=dt.timezone.utc)      # SQLite 는 시간대 정보를 잃는다


def observe_run(request: Request, run: EvaluationRun) -> None:
    """끝난 실행을 metrics 에 센다(상태 enum 과 소요 시간만; 모델·프롬프트·사용자는 라벨로 쓰지 않는다)."""
    t = getattr(request.app.state, "telemetry", None)
    if t is None:
        return
    st, fin = _aware(run.started_at) or _aware(run.created_at), _aware(run.finished_at)
    t.run_done(run.status.value, (fin - st).total_seconds() if st and fin else None)


def reconcile(db: Session, run: EvaluationRun, executor, timeout_seconds: int) -> bool:
    """실행 상태를 실제와 맞춘다. 바뀌면 True.
    - 실행기가 '결과 없이 끝났다'고 하면 failed (결과는 Job 이 API 로 올리므로, 끝났는데 결과가 없으면 실패다)
    - running 이 timeout 을 넘으면 실행기에 취소를 요청하고 timed_out"""
    if run.status != RunStatus.running:
        return False
    if run.job_name:
        try:
            st = executor.status(run.job_name)
        except Exception:
            st = "unknown"
        if st in ("failed", "succeeded"):
            run.status, run.finished_at = RunStatus.failed, _now()
            run.error = f"실행기가 결과를 올리지 않고 종료했다(상태: {st})"
            why = getattr(executor, "problem", None)           # 실행기가 시작 실패 사유를 알면 함께 보여 준다(예: 모델 키 Secret 없음, #73)
            if st == "failed" and callable(why):
                try:
                    detail = why(run.job_name)
                except Exception:
                    detail = None
                if detail:
                    run.error = f"평가 Job 이 시작하지 못했다: {detail}"
            audit.record(db, "system", "run.reconcile_failed", "run", run.id, run.project_id, {"executor_status": st})
            return True
    started = _aware(run.started_at) or _aware(run.created_at)
    if started and (_now() - started).total_seconds() > timeout_seconds:
        if run.job_name:
            try:
                executor.cancel(run.job_name)
            except Exception:
                pass
        run.status, run.finished_at, run.error = RunStatus.timed_out, _now(), f"시간 초과({timeout_seconds}초)로 중단했다"
        audit.record(db, "system", "run.timed_out", "run", run.id, run.project_id, {"timeout_seconds": timeout_seconds})
        return True
    return False


def _reconcile_all(ctx: Ctx, request: Request, runs) -> None:
    changed = False
    done = []
    for r in runs:
        if reconcile(ctx.db, r, request.app.state.executor, request.app.state.settings.run_timeout_seconds):
            changed = True
            done.append(r)
    if changed:
        ctx.db.commit()
        for r in done:
            observe_run(request, r)


@router.get("/projects/{slug}/runs", tags=["runs"])
def list_runs(request: Request, limit: int = 50, offset: int = 0, ctx: Ctx = Depends(project_access(Role.viewer))):
    q = select(EvaluationRun).where(EvaluationRun.project_id == ctx.project.id).order_by(EvaluationRun.created_at.desc()).limit(min(limit, 200)).offset(offset)
    runs = list(ctx.db.scalars(q))
    _reconcile_all(ctx, request, runs)
    return [run_out(r) for r in runs]


@router.get("/projects/{slug}/usage", tags=["usage"])
def project_usage(group: str = "team,agent", since: str | None = None, until: str | None = None, limit: int = 500,
                  ctx: Ctx = Depends(project_access(Role.viewer))):
    """성공한 실행의 저장된 결과 요약을 팀·에이전트·모델별로 합산한다(읽기 전용, DB 변경 없음, #130).
    비용은 가격을 모르면 0 이 아니라 null/partial 이다. 최근 limit(최대 1000)건만 본다."""
    from .. import usage as us
    try:
        group_by = us.parse_groups(group, ("team", "agent"))
        t_since, t_until = us.parse_window(since, until)
        n = us.clamp_limit(limit)
        q = (select(EvaluationRun).where(EvaluationRun.project_id == ctx.project.id, EvaluationRun.status == RunStatus.succeeded,
                                         EvaluationRun.result_summary.is_not(None))
             .order_by(EvaluationRun.created_at.desc()).limit(n))
        runs, skipped = us.records_from_runs(ctx.db.scalars(q))
        rows = us.aggregate(runs, group_by, t_since, t_until)
    except us.UsageError as e:
        raise HTTPException(422, str(e))
    return {"group_by": list(group_by), "groups": rows, "runs_considered": len(runs), "skipped_runs": skipped, "limit": n,
            "note": "저장된 결과 요약 기준. 비용이 '모름'이면 가격이 등록되지 않은 모델의 실행이 있다(0원이 아님)."}


@router.get("/projects/{slug}/runs/{run_id}", tags=["runs"])
def get_run(run_id: str, request: Request, include_result: bool = False, ctx: Ctx = Depends(project_access(Role.viewer))):
    run = _get(ctx.db, EvaluationRun, _uuid(run_id, "run_id"), ctx.project, "실행")
    _reconcile_all(ctx, request, [run])
    return run_out(run, with_result=include_result)


def _resolve_prompt(ctx: Ctx, raw: str) -> tuple[Prompt | None, str, list[str]]:
    """실행에 쓸 프롬프트 지정을 프롬프트 저장소 버전으로 해석한다. 반환: (저장소 버전 또는 None, 기록할 prompt_id, 경고).
    - `name@vN`: 그 버전(없으면 422). - `name:label`(latest 포함): 라벨이 가리키는 버전(없으면 422).
    - 이름만: 저장소에 있으면 최신 버전으로 해석하고 경고, 저장소에 없으면 파일 이름으로 실행(버전 정보 없음, 경고)."""
    db = ctx.db
    name, v = ver.split_ref(raw)
    if v is not None:
        p = db.scalar(select(Prompt).where(Prompt.project_id == ctx.project.id, Prompt.name == name, Prompt.version == v))
        if p is None:
            raise HTTPException(422, f"프롬프트 저장소에 {raw} 가 없다")
        return p, f"{p.name}@v{p.version}", []
    base, sep, label = raw.rpartition(":")
    if sep and base and label:
        if label == "latest":
            p = db.scalar(select(Prompt).where(Prompt.project_id == ctx.project.id, Prompt.name == base).order_by(Prompt.version.desc()).limit(1))
        else:
            pl = db.scalar(select(PromptLabel).where(PromptLabel.project_id == ctx.project.id, PromptLabel.name == base, PromptLabel.label == label))
            p = db.get(Prompt, pl.prompt_id) if pl else None
        if p is None:
            raise HTTPException(422, f"프롬프트 저장소에 {raw} 가 없다(이름 또는 라벨 확인)")
        return p, f"{p.name}@v{p.version}", []
    p = db.scalar(select(Prompt).where(Prompt.project_id == ctx.project.id, Prompt.name == raw).order_by(Prompt.version.desc()).limit(1))
    if p is not None:
        return p, f"{p.name}@v{p.version}", [f"프롬프트 {raw} 는 저장소의 최신 버전(v{p.version})으로 해석됐다. 버전을 고정하려면 {raw}@v{p.version} 으로 지정한다"]
    return None, raw, [f"프롬프트 {raw} 가 프롬프트 저장소에 없어 파일 이름으로 실행된다(버전 정보 없음). 저장소에 올리면 버전이 붙는다"]


def _llm_role_set(db) -> bool:
    from ..llm import service as _llm
    return _llm.effective_role(db, "cross_judge") is not None


def _cluster_cross_judge(db=None) -> str:
    """클러스터 Job 이 실제로 쓸 교차 판정 모델(#262): 차트 값이 없으면 arg run 기본값. 예산 추정이 Job 과 같은 값을 써야 한다."""
    from .. import judges
    if db is not None:      # 웹에서 지정한 교차 판정 모델이 있으면 그것(다음 실행부터 적용, 재배포 없음). 없거나 제공사가 꺼져 있으면 아래 Helm 값
        from ..llm import service as _llm
        role = _llm.effective_role(db, "cross_judge")
        if role:
            return role
    return os.environ.get("ARG_EVAL_CROSS_JUDGE") or judges.DEFAULT_CROSS


def _month_spend(ctx: Ctx) -> tuple[float, int]:
    """이번 달(UTC) 프로젝트 사용액(에이전트 + 판정, 측정·추정 합)과 비용을 모르는 실행 수. 진행 중인 클러스터 실행은 추정치로 더한다."""
    from .. import project_budget as pb, usage as us
    start = pb.month_start(_now())
    spent, unknown = 0.0, 0
    q = select(EvaluationRun).where(EvaluationRun.project_id == ctx.project.id, EvaluationRun.created_at >= start,
                                    EvaluationRun.external.is_(False))
    for r in ctx.db.scalars(q):
        if r.status in (RunStatus.queued, RunStatus.running):
            d = ctx.db.get(Dataset, r.dataset_id) if r.dataset_id else None
            est = pb.estimate_run(d.n_cases, r.repeats, r.model, r.judge, _cluster_cross_judge(ctx.db)) if d else None
            if est is None:
                unknown += 1
            else:
                spent += est
            continue
        if r.status in (RunStatus.failed, RunStatus.timed_out) and r.job_name:
            unknown += 1                  # 클러스터에서 돌다 실패한 실행도 호출 비용을 썼을 수 있다(결과가 없어 금액은 모름)
            continue
        if r.status != RunStatus.succeeded or not r.result_summary:
            continue
        try:
            rec = us.run_record(r.result_summary, f"run:{r.id}")
        except (KeyError, TypeError, AttributeError):
            unknown += 1
            continue
        if rec["agent_cost"] is None or rec["judge_cost"] is None:
            unknown += 1
        else:
            spent += rec["agent_cost"] + rec["judge_cost"]
    return spent, unknown


def _budget_gate(ctx: Ctx, ds: Dataset, model: str, repeats: int, judge: str | None) -> list[str]:
    """프로젝트 월 예산(#48). 넘을 것으로 추정되면 실행을 만들지 않고 422(거부도 감사 기록). 예산이 없으면 아무것도 하지 않는다."""
    if ctx.project.monthly_budget_usd is None:
        return []
    from .. import project_budget as pb
    spent, unknown = _month_spend(ctx)
    est = pb.estimate_run(ds.n_cases, repeats, model, judge, _cluster_cross_judge(ctx.db))
    res = pb.check(ctx.project.monthly_budget_usd, spent, unknown, est)
    if not res.allowed:
        audit.record(ctx.db, ctx.principal.subject, "run.budget_refused", "project", ctx.project.id, ctx.project.id,
                     {"reason": res.reason, "estimate_usd": est, "spent_usd": round(spent, 6), "budget_usd": ctx.project.monthly_budget_usd})
        ctx.db.commit()
        raise HTTPException(422, res.reason)
    w = [f"월 예산 ${ctx.project.monthly_budget_usd:g}: 이번 달 사용 ${spent:.4f} + 이 실행 추정 ${est:.4f}"]
    if unknown:
        w.append(f"이번 달 실행 {unknown}건은 비용을 몰라 예산 합계에서 빠졌다(가격 미설정 모델·예전 결과)")
    return w


def _start_run(ctx: Ctx, request: Request, ds: Dataset, policy_id, ref: str, model: str, prompt_id: str, repeats: int, judge: str | None,
               action: str, extra: dict | None = None, execute: bool = True) -> tuple[EvaluationRun, list[str]]:
    """실행 레코드를 만들고 실행기에 넘긴다(제출·재시도 공용). 실행기 오류는 요청을 실패시키지 않고 레코드에 남긴다.
    execute=False 면 외부(CI) 실행: 실행기를 부르지 않고 running 으로 두며 결과 업로드를 기다린다(시간 초과는 그대로 적용)."""
    warnings = []
    prompt_row, prompt_id, pw = _resolve_prompt(ctx, prompt_id)
    warnings += pw
    gw = request.app.state.model_gateway
    if gw.configured and not gw.price_registered(model):
        warnings.append(f"모델 {model} 의 가격이 게이트웨이에도 단가표(arg/prices.yaml)에도 없어 비용이 '미측정'으로 기록된다")
    ex = request.app.state.executor
    if execute:
        warnings += _budget_gate(ctx, ds, model, repeats, judge)
    run = EvaluationRun(project_id=ctx.project.id, dataset_id=ds.id, policy_id=policy_id, ref=RunRef(ref), model=model,
                        prompt_id=prompt_id, prompt_version_id=prompt_row.id if prompt_row else None, repeats=repeats, judge=judge, status=RunStatus.queued,
                        executor=(Executor(ex.name) if ex.name in {e.value for e in Executor} else Executor.ci) if execute else Executor.ci,
                        external=not execute, requested_by=ctx.principal.subject,
                        api_key_id=uuid.UUID(ctx.principal.api_key_id) if ctx.principal.api_key_id else None)
    ctx.db.add(run)
    ctx.db.flush()
    if not execute:
        run.status, run.started_at = RunStatus.running, _now()
        audit.record(ctx.db, ctx.principal.subject, action, "run", run.id, ctx.project.id,
                     {"model": model, "prompt_id": prompt_id, "prompt_version_id": str(prompt_row.id) if prompt_row else None, "repeats": repeats, "dataset": ds.digest, "external": True, **(extra or {})})
        return run, warnings
    try:
        run.job_name = ex.submit(RunRequest(run_id=str(run.id), project_slug=ctx.project.slug, ref=ref, model=model, prompt_id=prompt_id,
                                            repeats=repeats, judge=judge, dataset_name=ds.name, dataset_version=ds.version,
                                            dataset_digest=ds.digest, dataset_source_uri=ds.source_uri, dataset_id=str(ds.id),
                                            prompt_source="registry" if prompt_row else None,
                                            cross_judge=_cluster_cross_judge(ctx.db) if _llm_role_set(ctx.db) else None))
        if ex.name != "noop":
            run.status, run.started_at = RunStatus.running, _now()
    except Exception as e:   # 내부 오류 문자열은 길이만 제한한다
        run.status, run.error, run.finished_at = RunStatus.failed, f"실행기 오류: {type(e).__name__}: {str(e)[:300]}", _now()
        observe_run(request, run)
    audit.record(ctx.db, ctx.principal.subject, action, "run", run.id, ctx.project.id,
                 {"model": model, "prompt_id": prompt_id, "prompt_version_id": str(prompt_row.id) if prompt_row else None, "repeats": repeats, "dataset": ds.digest, **(extra or {})})
    return run, warnings


@router.post("/projects/{slug}/runs", status_code=202, tags=["runs"])
def submit_run(body: RunIn, request: Request, ctx: Ctx = Depends(project_access(Role.evaluator))):
    ds = _get(ctx.db, Dataset, _uuid(body.dataset_id, "dataset_id"), ctx.project, "데이터셋")
    pid = _get(ctx.db, Policy, _uuid(body.policy_id, "policy_id"), ctx.project, "정책").id if body.policy_id else None
    run, warnings = _start_run(ctx, request, ds, pid, body.ref, body.model, body.prompt_id, body.repeats, body.judge, "run.submit",
                               execute=body.execute)
    ctx.db.commit()
    return {**run_out(run), "warnings": warnings}


@router.post("/projects/{slug}/runs/{run_id}/retry", status_code=202, tags=["runs"])
def retry_run(run_id: str, request: Request, ctx: Ctx = Depends(project_access(Role.evaluator))):
    """실패·시간 초과·취소된 실행을 같은 설정으로 새 실행으로 다시 시작한다(원래 실행 레코드는 그대로 남는다)."""
    old = _get(ctx.db, EvaluationRun, _uuid(run_id, "run_id"), ctx.project, "실행")
    if old.status not in (RunStatus.failed, RunStatus.timed_out, RunStatus.cancelled):
        raise HTTPException(409, f"재시도는 failed/timed_out/cancelled 실행에만 쓸 수 있다(현재 {old.status.value})")
    ds = ctx.db.get(Dataset, old.dataset_id) if old.dataset_id else None
    if ds is None:
        raise HTTPException(409, "원래 데이터셋을 찾을 수 없어 재시도할 수 없다")
    run, warnings = _start_run(ctx, request, ds, old.policy_id, old.ref.value, old.model, old.prompt_id, old.repeats, old.judge,
                               "run.retry", {"retry_of": str(old.id)}, execute=not old.external)
    ctx.db.commit()
    return {**run_out(run), "warnings": warnings, "retry_of": str(old.id)}


@router.post("/projects/{slug}/runs/{run_id}/cancel", tags=["runs"])
def cancel_run(run_id: str, request: Request, ctx: Ctx = Depends(project_access(Role.evaluator))):
    run = _get(ctx.db, EvaluationRun, _uuid(run_id, "run_id"), ctx.project, "실행")
    if run.status in TERMINAL:
        raise HTTPException(409, f"이미 끝난 실행이다({run.status.value})")
    if run.job_name:
        try:
            request.app.state.executor.cancel(run.job_name)
        except Exception:
            pass          # 취소 요청 실패는 상태 기록과 무관하게 사용자에게 취소로 보인다(실행기가 이후 정리)
    run.status, run.finished_at = RunStatus.cancelled, _now()
    audit.record(ctx.db, ctx.principal.subject, "run.cancel", "run", run.id, ctx.project.id)
    ctx.db.commit()
    observe_run(request, run)
    return run_out(run)


@router.post("/projects/{slug}/runs/{run_id}/result", tags=["runs"])
def upload_result(run_id: str, body: RunResultIn, request: Request, ctx: Ctx = Depends(project_access(Role.evaluator))):
    """CI 또는 일회성 Job 이 결과를 올린다. 형식이 틀리면 실행을 failed 로 기록하고 422 를 돌려준다(결과 형식 오류는 항상 차단)."""
    from ..adapter import validate
    run = _get(ctx.db, EvaluationRun, _uuid(run_id, "run_id"), ctx.project, "실행")
    if run.status in {RunStatus.cancelled, RunStatus.succeeded, RunStatus.timed_out}:
        raise HTTPException(409, f"이미 {run.status.value} 상태라 결과를 받을 수 없다")
    # 외부(CI) 실행은 클러스터가 돌린 것이 아니다: 예약한 주체(또는 approver 이상)만 결과를 올린다
    if run.external and ctx.principal.subject != run.requested_by and not has_role(ctx.role, Role.approver):
        raise HTTPException(403, "외부 실행 결과는 예약한 주체 또는 approver 이상만 올릴 수 있다")
    if body.status == "failed":
        run.status, run.error, run.finished_at = RunStatus.failed, (body.error or "평가 실행 실패")[:2000], _now()
        audit.record(ctx.db, ctx.principal.subject, "run.result_failed", "run", run.id, ctx.project.id, {"error": (body.error or "")[:200]})
        ctx.db.commit()
        observe_run(request, run)
        return run_out(run)
    if not body.result:
        raise HTTPException(422, "status=succeeded 에는 result 가 필요하다")
    try:
        validate(body.result)
    except Exception as e:
        run.status, run.error, run.finished_at = RunStatus.failed, f"결과 형식 오류: {str(e)[:300]}", _now()
        audit.record(ctx.db, ctx.principal.subject, "run.result_invalid", "run", run.id, ctx.project.id)
        ctx.db.commit()
        observe_run(request, run)
        raise HTTPException(422, "결과가 arg-result 스키마에 맞지 않아 실행을 실패로 기록했다")
    run.result_summary = slim(body.result)
    run.status, run.artifact_uri, run.finished_at, run.error = RunStatus.succeeded, body.artifact_uri, _now(), None
    audit.record(ctx.db, ctx.principal.subject, "run.result", "run", run.id, ctx.project.id, {"cases": len(body.result.get("cases", []))})
    ctx.db.commit()
    observe_run(request, run)
    return run_out(run)


# ----------------------------------------------------------------------------- 비교
@router.post("/projects/{slug}/comparisons", status_code=201, tags=["comparisons"])
def create_comparison(body: ComparisonIn, ctx: Ctx = Depends(project_access(Role.evaluator))):
    base = _get(ctx.db, EvaluationRun, _uuid(body.base_run_id, "base_run_id"), ctx.project, "base 실행")
    head = _get(ctx.db, EvaluationRun, _uuid(body.head_run_id, "head_run_id"), ctx.project, "head 실행")
    for r, name in ((base, "base"), (head, "head")):
        if r.status != RunStatus.succeeded or not r.result_summary:
            raise HTTPException(409, f"{name} 실행이 성공 상태가 아니다({r.status.value})")
    result = cp.compare(base.result_summary, head.result_summary)
    # 출처: 외부(CI) 업로드 결과가 섞였는지 비교 결과·감사에 남긴다(클러스터가 돌린 것과 구분)
    ext = [name for r, name in ((base, "base"), (head, "head")) if r.external]
    result["provenance"] = {"base_executor": base.executor.value, "head_executor": head.executor.value,
                            "base_external": base.external, "head_external": head.external}
    if ext:
        result.setdefault("comparison", {}).setdefault("advisory", []).append(
            f"{'·'.join(ext)} 결과는 외부(CI)에서 올린 것이다(클러스터에서 재현하지 않음) — 출처: " + ", ".join(f"{n}={r.requested_by}" for r, n in ((base, "base"), (head, "head")) if r.external))
    c = Comparison(project_id=ctx.project.id, base_run_id=base.id, head_run_id=head.id, result=result)
    ctx.db.add(c)
    ctx.db.flush()
    audit.record(ctx.db, ctx.principal.subject, "comparison.create", "comparison", c.id, ctx.project.id,
                 {"base": str(base.id), "head": str(head.id), **({"external": ext} if ext else {})})
    ctx.db.commit()
    return {"id": str(c.id), "base_run_id": str(base.id), "head_run_id": str(head.id), "result": result}


def _comparison(ctx: Ctx, comparison_id: str) -> Comparison:
    return _get(ctx.db, Comparison, _uuid(comparison_id, "comparison_id"), ctx.project, "비교")


@router.get("/projects/{slug}/comparisons", tags=["comparisons"])
def list_comparisons(limit: int = 50, ctx: Ctx = Depends(project_access(Role.viewer))):
    q = select(Comparison).where(Comparison.project_id == ctx.project.id).order_by(Comparison.created_at.desc()).limit(min(limit, 200))
    def side(c, k):        # 목록에서 무엇과 무엇을 비교했는지 알아볼 수 있게(모델·프롬프트·데이터셋)
        b = c.result.get(k) or {}
        return {"model": (b.get("agent") or {}).get("model"), "prompt_id": (b.get("agent") or {}).get("prompt_id"),
                "dataset": (b.get("dataset") or {}).get("id"), "ref": b.get("ref")}
    return [{"id": str(c.id), "base_run_id": str(c.base_run_id), "head_run_id": str(c.head_run_id), "created_at": _iso(c.created_at),
             "summary": c.result.get("summary"), "comparable": c.result.get("comparison", {}).get("comparability", {}).get("comparable"),
             "base": side(c, "base"), "head": side(c, "head")}
            for c in ctx.db.scalars(q)]


@router.get("/projects/{slug}/comparisons/{comparison_id}", tags=["comparisons"])
def get_comparison(comparison_id: str, ctx: Ctx = Depends(project_access(Role.viewer))):
    c = _comparison(ctx, comparison_id)
    return {"id": str(c.id), "base_run_id": str(c.base_run_id), "head_run_id": str(c.head_run_id), "result": c.result}


@router.get("/projects/{slug}/comparisons/{comparison_id}/judges", tags=["comparisons"])
def comparison_judges(comparison_id: str, ctx: Ctx = Depends(project_access(Role.viewer))):
    """판정 모델별 결론, 갈린 케이스, 최종 결정(#337). head(PR) 실행 기준이며 n 은 두 판정이 모두 채점한 호출 수다.
    케이스의 conclusion: pass·fail(재검토로 일치), human_reviewed(사람이 검토함), unresolved(그 밖)."""
    c = _comparison(ctx, comparison_id)
    head = ctx.db.get(EvaluationRun, c.head_run_id)
    out = cp.judge_divergence(head.result_summary or {})
    reviewed = set(ctx.db.scalars(select(AuditLog.target_id).where(AuditLog.project_id == ctx.project.id, AuditLog.action == "review.score",
                                                          AuditLog.target_id.startswith(f"{head.id}:"))))
    for case in out["cases"]:
        if f"{head.id}:{case['case_id']}" in reviewed:
            case["conclusion"] = "human_reviewed"
    d = ctx.db.scalar(select(ReleaseDecision).where(ReleaseDecision.comparison_id == c.id).order_by(ReleaseDecision.created_at.desc()).limit(1))
    return {"comparison_id": str(c.id), "head_run_id": str(head.id), **out, "decision": decision_out(d) if d else None}


# ----------------------------------------------------------------------------- release 결정
def _load_stored(spec: dict) -> pol.Policy:
    """DB 에 저장된 정책을 읽는다. 검증이 엄격해지기 전에 저장된 정책(#498)은 500 대신 이유를 알린다.
    안내를 앞에 두는 것은 CI 로그가 긴 detail 의 뒤를 자르기 때문이다(arg/ci_gate.py)."""
    try:
        return pol.load(spec)
    except pol.PolicyError as e:
        raise HTTPException(422, f"저장된 정책이 올바르지 않다. YAML 을 고쳐 새 버전으로 등록하라: {e}")


def _effective_policy(ctx: Ctx, policy_row: Policy, comparison: Comparison) -> pol.Policy:
    """정책 spec 의 approval 블록은 무시하고 **DB 의 승인 상태**를 원본으로 쓴다(데이터셋 승인 + threshold 승인)."""
    _load_stored(policy_row.spec)     # approval 을 덮어쓰기 전에 원본을 검증한다(덮어쓰면 모르는 키가 사라진다)
    spec = copy.deepcopy(policy_row.spec)
    digest = ((comparison.result.get("head") or {}).get("dataset") or {}).get("digest")
    approved_ds = ctx.db.scalar(select(Dataset).where(Dataset.project_id == ctx.project.id, Dataset.digest == digest, Dataset.approved.is_(True))) if digest else None
    spec["approval"] = {"dataset_digest": digest if approved_ds else None, "thresholds_approved": bool(policy_row.thresholds_approved)}
    if not policy_row.thresholds_approved:
        spec["mode"] = "enforce"      # observe(#328)는 approver 가 기준값을 승인한 정책에서만 효력이 있다. 미승인 정책으로 차단을 끌 수 없다
    return _load_stored(spec)


@router.post("/projects/{slug}/comparisons/{comparison_id}/decision", status_code=201, tags=["decisions"])
def create_decision(comparison_id: str, body: DecisionIn, request: Request, ctx: Ctx = Depends(project_access(Role.evaluator))):
    c = _comparison(ctx, comparison_id)
    pr = _get(ctx.db, Policy, _uuid(body.policy_id, "policy_id"), ctx.project, "정책")
    out = pol.decide(c.result, _effective_policy(ctx, pr, c))
    out["policy"]["version"] = pr.version      # spec "version" is the schema version (always 1); record the DB policy version (#338)
    d = ReleaseDecision(comparison_id=c.id, policy_id=pr.id, decision=Decision(out["decision"]), reasons=out["reasons"], mode=out["mode"], decided_by=ctx.principal.subject,
                        detail=_decision_detail(out))
    ctx.db.add(d)
    ctx.db.flush()
    audit.record(ctx.db, ctx.principal.subject, "decision.create", "decision", d.id, ctx.project.id, {"decision": out["decision"], "comparison": str(c.id)})
    queued = _notify_decision(ctx, d, pr, request.app.state.settings.public_origin)
    ctx.db.commit()
    if queued:
        request.app.state.notifier.wake()
    if getattr(request.app.state, "telemetry", None) is not None:
        request.app.state.telemetry.decision(out["decision"], out["mode"])
    return {**decision_out(d), "exit_code": out["exit_code"], "approved": out["approved"]}


def _notify_decision(ctx: Ctx, d: ReleaseDecision, policy_row: Policy, origin: str) -> int:
    """Queue fail / not_ready decisions in the same transaction (#323). Sending happens in the background worker."""
    if d.decision not in (Decision.fail, Decision.not_ready):
        return 0
    event = f"gate.{d.decision.value}"
    title = notify.EVENTS[event] + (" · 관찰 모드(차단 안 함)" if d.mode == "observe" else "")
    return notify.notify(ctx.db, event, {"title": title, "severity": "critical" if d.decision == Decision.fail else "warning",
                                         "project": f"{ctx.project.name} ({ctx.project.slug})", "link": f"{origin}/" if origin else None},
                         dedup_key=f"{event}:{d.comparison_id}:{policy_row.id}")


def _decision_detail(out: dict) -> dict:
    """결정 값을 바꾸지 않는 부가 정보(#329·#335·#337, D1). PR 코멘트·통계가 같은 값을 읽는다."""
    keep = {k: out[k] for k in ("requires_approval", "improvement", "judge_reliability") if out.get(k) not in (None, {}, False)}
    p = out.get("policy") or {}
    keep["policy"] = {k: p[k] for k in ("name", "version", "digest", "chain", "checks", "on_warn") if p.get(k) is not None}
    return keep


@router.get("/projects/{slug}/comparisons/{comparison_id}/decisions", tags=["decisions"])
def list_decisions(comparison_id: str, ctx: Ctx = Depends(project_access(Role.viewer))):
    c = _comparison(ctx, comparison_id)
    return [decision_out(d) for d in ctx.db.scalars(select(ReleaseDecision).where(ReleaseDecision.comparison_id == c.id).order_by(ReleaseDecision.created_at.desc()))]


@router.get("/projects/{slug}/decisions/stats", tags=["decisions"])
def decision_stats(since: str | None = None, until: str | None = None, warn_counts_as: str = "both", ctx: Ctx = Depends(project_access(Role.viewer))):
    """게이트 운영 지표 1단계(#169): 기간의 판정 비율, 차단 비율, not_ready·fail·warn 사유(강제된 것만)별 건수, 예외 승인 수."""
    from .. import gate_stats as gs, usage as us
    t_since, t_until = us.parse_iso(since) if since else None, us.parse_iso(until) if until else None
    if (since and t_since is None) or (until and t_until is None):
        raise HTTPException(422, "since/until 은 ISO 날짜(예: 2026-11-01)")
    q = (select(ReleaseDecision, Comparison.result, Policy).join(Comparison, Comparison.id == ReleaseDecision.comparison_id)
         .outerjoin(Policy, Policy.id == ReleaseDecision.policy_id)
         .where(Comparison.project_id == ctx.project.id))
    recs = []
    for d, result, p in ctx.db.execute(q):
        at = d.created_at if d.created_at is None or d.created_at.tzinfo else d.created_at.replace(tzinfo=dt.timezone.utc)
        det = d.detail or {}
        info = det.get("policy") or {}
        if p is not None:
            # A policy spec is never rewritten (each upload adds a row), so the row is accurate even for decisions saved before #338.
            # No digest here: it comes from the uploaded spec and can be stale after an edit, which would merge two versions.
            info = {"name": p.name, "version": p.version, "checks": (p.spec.get("resolved") or {}).get("checks")}
        dataset = ((result or {}).get("head") or {}).get("dataset") or {}
        recs.append(gs.record_from_gate({"decision": d.decision.value, "reasons": d.reasons, "requires_approval": det.get("requires_approval"),
                                         "policy": info, "dataset_digest": dataset.get("digest")},
                                        at, overridden=bool(d.overridden_by), outcome=d.outcome, mode=d.mode))
    try:
        return gs.summarize(recs, t_since, t_until, warn_counts_as=warn_counts_as)
    except gs.StatsError as e:
        raise HTTPException(422, str(e))


@router.get("/projects/{slug}/decisions", tags=["decisions"])
def list_project_decisions(limit: int = 100, ctx: Ctx = Depends(project_access(Role.viewer))):
    """프로젝트의 최근 release 결정 목록(읽기 전용, 최신순). 대시보드가 비교마다 결정을 따로 불러오지 않게 한다(#15).
    프로젝트 경계는 비교(Comparison.project_id)로 건다. 응답에 비교 결과 본문은 싣지 않는다."""
    q = (select(ReleaseDecision).join(Comparison, Comparison.id == ReleaseDecision.comparison_id)
         .where(Comparison.project_id == ctx.project.id).order_by(ReleaseDecision.created_at.desc()).limit(max(1, min(limit, 500))))
    return [decision_out(d) for d in ctx.db.scalars(q)]


def _overridable(d: ReleaseDecision) -> bool:
    """승인 부재(not_ready, 또는 fail 에 승인 부재 사유가 함께 있는 경우)·비교 불가·형식 오류·필수 지표 누락은 override 할 수 없다. 승인된 threshold 위반(fail/warn)만 가능하다."""
    if d.decision not in (Decision.fail, Decision.warn):
        return False
    # 승인 부재(approval.*)가 함께 있으면 override 할 수 없다: 승인 전에도 하락이 fail 로 막히게 됐으므로(2026-11-18 방안 A),
    # fail 이어도 승인 안 된 결정을 override 로 통과시키면 승인 절차를 건너뛰게 된다.
    if any(str(r.get("rule", "")).startswith("approval.") for r in d.reasons):
        return False
    for r in d.reasons:
        if r["severity"] == "fail" and r["enforced"] and (
                not r["rule"].startswith("metric.") or "누락" in r["message"]      # "누락": 예전에 저장된 결정에는 kind 가 없다
                or r.get("kind") in ("not_comparable", "not_measured", "input")):
            return False
    return True


@router.post("/projects/{slug}/decisions/{decision_id}/override", tags=["decisions"])
def override_decision(decision_id: str, body: OverrideIn, ctx: Ctx = Depends(project_access(Role.approver))):
    d = ctx.db.get(ReleaseDecision, _uuid(decision_id, "decision_id"))
    if d is None or ctx.db.get(Comparison, d.comparison_id).project_id != ctx.project.id:
        raise HTTPException(404, "결정을 찾을 수 없다")
    pol_row = ctx.db.get(Policy, d.policy_id) if d.policy_id else None
    allowed = [str(s) for s in ((pol_row.spec or {}).get("approvers") or [])] if pol_row else []
    if allowed and ctx.principal.subject not in allowed:      # 정책 approvers(P3): 목록 밖은 프로젝트 역할이 높아도 승인할 수 없다
        raise HTTPException(403, "이 정책은 승인자를 지정했다. 지정된 승인자만 승인할 수 있다")
    if not _overridable(d):
        raise HTTPException(409, "이 결정은 override 할 수 없다(승인 부재·비교 불가·형식 오류·필수 지표 누락은 원인을 해결해야 한다)")
    d.overridden_by, d.override_reason, d.overridden_at = ctx.principal.subject, body.reason, dt.datetime.now(dt.timezone.utc)
    audit.record(ctx.db, ctx.principal.subject, "decision.override", "decision", d.id, ctx.project.id,
                 {"reason": body.reason, "original": d.decision.value, "wait_seconds": _approval_wait_seconds(d)})
    ctx.db.commit()
    return decision_out(d)


@router.post("/projects/{slug}/decisions/{decision_id}/outcome", tags=["decisions"])
def mark_outcome(decision_id: str, body: OutcomeIn, ctx: Ctx = Depends(project_access(Role.approver))):
    """오탐·미탐 표시(#183). 결정 자체는 바꾸지 않는다. 다시 표시하면 마지막 값이 남고 감사 기록에 이전 값이 남는다."""
    d = ctx.db.get(ReleaseDecision, _uuid(decision_id, "decision_id"))
    if d is None or ctx.db.get(Comparison, d.comparison_id).project_id != ctx.project.id:
        raise HTTPException(404, "결정을 찾을 수 없다")
    if body.outcome == "false_positive" and d.decision.value not in ("fail", "not_ready", "warn"):
        raise HTTPException(422, "오탐(false_positive)은 막거나 경고한 결정(fail·not_ready·warn)에만 붙인다")
    if body.outcome == "false_negative" and d.decision.value not in ("pass", "warn"):
        raise HTTPException(422, "미탐(false_negative)은 통과시킨 결정(pass·warn)에만 붙인다")
    old = d.outcome
    d.outcome, d.outcome_by, d.outcome_note, d.outcome_at = body.outcome, ctx.principal.subject, body.note, _now()
    audit.record(ctx.db, ctx.principal.subject, "decision.outcome", "decision", d.id, ctx.project.id,
                 {"old": old, "new": body.outcome, "decision": d.decision.value, "note": body.note[:200]})
    ctx.db.commit()
    return decision_out(d)


# ----------------------------------------------------------------------------- 사람 검토 큐
@router.get("/projects/{slug}/runs/{run_id}/review-queue", tags=["review"])
def review_queue(run_id: str, top: float | None = None, ctx: Ctx = Depends(project_access(Role.viewer))):
    run = _get(ctx.db, EvaluationRun, _uuid(run_id, "run_id"), ctx.project, "실행")
    if not run.result_summary:
        raise HTTPException(409, "결과가 아직 없는 실행이다")
    done = {a.target_id for a in ctx.db.scalars(select(AuditLog).where(AuditLog.project_id == ctx.project.id, AuditLog.action == "review.score"))}
    items = rv.candidates(run.result_summary, top)
    for it in items:
        it["reviewed"] = f"{run.id}:{it['case_id']}" in done
    return {"run_id": str(run.id), "top_fraction": top if top is not None else rv.top_fraction(), "items": items}


def _review_record(run: EvaluationRun, case_id: str, score: float | None, answered_at: dt.datetime,
                   queued_fallback: dt.datetime | None = None) -> dict:
    """검토 감사 기록에 붙이는 값(#336): 원인, 큐 진입·응답 시각, 사람에게 오기 전 점수, 최종 결론. 모르는 값은 None 으로 둔다."""
    # only one repeat per case carries human_review (the first one that escalated)
    hr = next((c["human_review"] for c in (run.result_summary or {}).get("cases", [])
               if c.get("case_id") == case_id and c.get("human_review")), {})
    queued_at = hr.get("queued_at")
    if not queued_at and queued_fallback:
        queued_at = _ensure_aware(queued_fallback).isoformat(timespec="seconds")
    return {"cause": hr.get("cause"), "queued_at": queued_at, "answered_at": answered_at.isoformat(timespec="seconds"),
            "model_score": hr.get("model_score"), "final_decision": hq.final_decision(hr.get("model_score"), score)}


@router.post("/projects/{slug}/runs/{run_id}/review/{case_id}", tags=["review"])
def review_case(run_id: str, case_id: str, body: ReviewIn, ctx: Ctx = Depends(project_access(Role.evaluator))):
    run = _get(ctx.db, EvaluationRun, _uuid(run_id, "run_id"), ctx.project, "실행")
    known = {c["case_id"] for c in (run.result_summary or {}).get("cases", [])}
    if case_id not in known:
        raise HTTPException(404, "이 실행에 없는 케이스다")
    audit.record(ctx.db, ctx.principal.subject, "review.score", "review", f"{run.id}:{case_id}", ctx.project.id,
                 {"score": body.score, "note": body.note, **_review_record(run, case_id, body.score, _now())})
    ctx.db.commit()
    return {"run_id": str(run.id), "case_id": case_id, "score": body.score, "reviewer": ctx.principal.subject}


# ----------------------------------------------------------------------------- 점수 척도(ScoreConfig) (#55)
def score_config_out(c: ScoreConfig) -> dict:
    return {"id": str(c.id), "name": c.name, "data_type": c.data_type.value,
            "min_value": c.min_value, "max_value": c.max_value, "categories": c.categories,
            "description": c.description, "is_archived": c.is_archived, "created_at": _iso(c.created_at)}


@router.get("/projects/{slug}/score-configs", tags=["scores"])
def list_score_configs(include_archived: bool = False, ctx: Ctx = Depends(project_access(Role.viewer))):
    stmt = select(ScoreConfig).where(ScoreConfig.project_id == ctx.project.id)
    if not include_archived:
        stmt = stmt.where(ScoreConfig.is_archived.is_(False))
    return [score_config_out(c) for c in ctx.db.scalars(stmt.order_by(ScoreConfig.name))]


@router.post("/projects/{slug}/score-configs", status_code=201, tags=["scores"])
def create_score_config(body: ScoreConfigIn, ctx: Ctx = Depends(project_access(Role.approver))):
    """점수 척도를 정의한다(검토·judge 점수 계약). 타입별 필드 조합을 서버가 검증한다."""
    dtype = ScoreDataType(body.data_type)
    if dtype is ScoreDataType.numeric:
        if body.min_value is not None and body.max_value is not None and body.min_value > body.max_value:
            raise HTTPException(422, "min_value 는 max_value 보다 클 수 없다")
        categories = None
    elif dtype is ScoreDataType.categorical:
        values = [c.get("value") for c in (body.categories or [])]
        if len(values) < 1:
            raise HTTPException(422, "categorical 은 categories 가 1개 이상이어야 한다")
        if len(values) != len({str(v) for v in values}):
            raise HTTPException(422, "categories 의 value 는 중복될 수 없다")
        categories = body.categories
    else:   # boolean
        categories = None

    if ctx.db.scalar(select(ScoreConfig).where(ScoreConfig.project_id == ctx.project.id, ScoreConfig.name == body.name)):
        raise HTTPException(409, "같은 이름의 점수 척도가 이미 있다")
    c = ScoreConfig(project_id=ctx.project.id, name=body.name, data_type=dtype,
                    min_value=body.min_value if dtype is ScoreDataType.numeric else None,
                    max_value=body.max_value if dtype is ScoreDataType.numeric else None,
                    categories=categories, description=body.description, is_archived=False)
    ctx.db.add(c)
    ctx.db.flush()
    audit.record(ctx.db, ctx.principal.subject, "score_config.create", "score_config", c.id, ctx.project.id,
                 {"name": c.name, "data_type": c.data_type.value})
    ctx.db.commit()
    return score_config_out(c)


@router.post("/projects/{slug}/score-configs/{config_id}/archive", tags=["scores"])
def archive_score_config(config_id: str, ctx: Ctx = Depends(project_access(Role.approver))):
    """척도를 보관(soft delete)한다. 과거 점수는 남고 새 점수 입력만 막힌다(validate_score)."""
    c = _get(ctx.db, ScoreConfig, _uuid(config_id, "config_id"), ctx.project, "점수 척도")
    c.is_archived = True
    audit.record(ctx.db, ctx.principal.subject, "score_config.archive", "score_config", c.id, ctx.project.id, {"name": c.name})
    ctx.db.commit()
    return score_config_out(c)


# ----------------------------------------------------------------------------- 영속 검토 큐 (#56)
LOCK_TTL = dt.timedelta(minutes=30)   # 잡은 뒤 이 시간 지나면 다른 사람이 다시 claim 가능(stale 락 해제)


def _prompt_out(p: Prompt, labels: list[str] | None = None) -> dict:
    return {"id": str(p.id), "name": p.name, "version": p.version, "body": p.body, "config": p.config,
            "tags": p.tags or [], "labels": labels or [], "created_by": p.created_by, "created_at": _iso(p.created_at)}


PROTECTED_LABEL = "production"   # 이 라벨 지정/이동은 approver + 사유(배포 전환). 그 밖은 evaluator.


@router.get("/projects/{slug}/prompts", tags=["prompts"])
def list_prompts(ctx: Ctx = Depends(project_access(Role.viewer))):
    """프롬프트 버전 목록(최신 버전 우선). 각 버전에 붙은 라벨을 함께 보여 준다."""
    rows = list(ctx.db.scalars(select(Prompt).where(Prompt.project_id == ctx.project.id)
                               .order_by(Prompt.name, Prompt.version.desc())))
    labels = ctx.db.scalars(select(PromptLabel).where(PromptLabel.project_id == ctx.project.id))
    by_prompt: dict[uuid.UUID, list[str]] = {}
    for lb in labels:
        by_prompt.setdefault(lb.prompt_id, []).append(lb.label)
    return [_prompt_out(p, sorted(by_prompt.get(p.id, []))) for p in rows]


@router.post("/projects/{slug}/prompts", status_code=201, tags=["prompts"])
def create_prompt(body: PromptIn, ctx: Ctx = Depends(project_access(Role.evaluator))):
    """새 프롬프트 버전(불변). version 은 같은 name 의 max+1. 동시 생성 경쟁은 유니크 제약으로 막고 409 로 알린다."""
    version = (ctx.db.scalar(select(func.max(Prompt.version)).where(
        Prompt.project_id == ctx.project.id, Prompt.name == body.name)) or 0) + 1
    p = Prompt(project_id=ctx.project.id, name=body.name, version=version, body=body.body,
               config=body.config, tags=body.tags, created_by=ctx.principal.subject)
    ctx.db.add(p)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "같은 버전이 동시에 생성됐다. 다시 시도하라")
    audit.record(ctx.db, ctx.principal.subject, "prompt.create", "prompt", p.id, ctx.project.id,
                 {"name": p.name, "version": version})
    ctx.db.commit()
    return _prompt_out(p)


@router.get("/projects/{slug}/prompts/{name}/versions/{version}", tags=["prompts"])
def get_prompt_version(name: str, version: int, ctx: Ctx = Depends(project_access(Role.viewer))):
    """프롬프트 한 버전의 본문과 내용 지문. 평가 Job 이 `name@vN` 으로 지정된 실행의 본문을 읽는 데 쓴다."""
    p = ctx.db.scalar(select(Prompt).where(Prompt.project_id == ctx.project.id, Prompt.name == name, Prompt.version == version))
    if p is None:
        raise HTTPException(404, "프롬프트 버전을 찾을 수 없다")
    return {**_prompt_out(p), "digest": ver.prompt_digest(p.body)}


@router.get("/projects/{slug}/prompts/{name}/labels", tags=["prompts"])
def list_prompt_labels(name: str, ctx: Ctx = Depends(project_access(Role.viewer))):
    """이 name 의 라벨 → 버전 매핑. 'latest' 는 저장하지 않고 max(version) 으로 계산해 함께 돌려준다."""
    rows = list(ctx.db.scalars(select(PromptLabel).where(
        PromptLabel.project_id == ctx.project.id, PromptLabel.name == name)))
    out = {lb.label: str(lb.prompt_id) for lb in rows}
    latest = ctx.db.scalar(select(Prompt).where(Prompt.project_id == ctx.project.id, Prompt.name == name)
                           .order_by(Prompt.version.desc()).limit(1))
    return {"name": name, "labels": out, "latest_version": latest.version if latest else None,
            "latest_id": str(latest.id) if latest else None}


@router.put("/projects/{slug}/prompts/{name}/labels", tags=["prompts"])
def set_prompt_label(name: str, body: PromptLabelIn, ctx: Ctx = Depends(project_access(Role.evaluator))):
    """라벨 지정/이동: (name, label) → 특정 버전. 'production' 은 approver + 사유가 필요하다(배포 전환).

    (project, name, label) 유니크라 UPDATE 한 번으로 이동하고 유일성은 DB 가 보장한다.
    """
    if body.label == PROTECTED_LABEL:
        if not has_role(ctx.role, Role.approver):
            raise HTTPException(403, f"'{PROTECTED_LABEL}' 라벨 지정은 승인자(approver) 권한이 필요하다")
        if not (body.evidence and body.evidence.strip()):
            raise HTTPException(422, f"'{PROTECTED_LABEL}' 라벨 이동에는 사유(evidence)가 필요하다")
    p = ctx.db.get(Prompt, _uuid(body.prompt_id, "prompt_id"))
    if p is None or p.project_id != ctx.project.id or p.name != name:
        raise HTTPException(404, "이 name 의 프롬프트 버전을 찾을 수 없다")
    existing = ctx.db.scalar(select(PromptLabel).where(
        PromptLabel.project_id == ctx.project.id, PromptLabel.name == name, PromptLabel.label == body.label))
    prev = str(existing.prompt_id) if existing else None
    if existing:
        existing.prompt_id, existing.moved_by = p.id, ctx.principal.subject
    else:
        ctx.db.add(PromptLabel(project_id=ctx.project.id, name=name, label=body.label,
                               prompt_id=p.id, moved_by=ctx.principal.subject))
    audit.record(ctx.db, ctx.principal.subject, "prompt.label", "prompt", p.id, ctx.project.id,
                 {"name": name, "label": body.label, "to_version": p.version, "from_prompt_id": prev,
                  "evidence": body.evidence})
    ctx.db.commit()
    return {"name": name, "label": body.label, "prompt_id": str(p.id), "version": p.version}


# ----------------------------------------------------------------------------- 멤버 초대 (#59)
def _invitation_out(inv: MembershipInvitation) -> dict:
    """초대 메타. token_hash·평문은 절대 싣지 않는다. 상태는 컬럼이 아니라 시각에서 파생한다."""
    now = _now()
    if inv.accepted_at is not None:
        status = "accepted"
    elif inv.revoked_at is not None:
        status = "revoked"
    elif _ensure_aware(inv.expires_at) <= now:
        status = "expired"
    else:
        status = "pending"
    return {"id": str(inv.id), "email": inv.email, "role": inv.role.value, "status": status,
            "invited_by": inv.invited_by, "expires_at": _iso(inv.expires_at),
            "accepted_at": _iso(inv.accepted_at) if inv.accepted_at else None,
            "accepted_by": inv.accepted_by, "created_at": _iso(inv.created_at)}


@router.get("/projects/{slug}/invitations", tags=["projects"])
def list_invitations(ctx: Ctx = Depends(project_access(Role.approver))):
    rows = ctx.db.scalars(select(MembershipInvitation)
                          .where(MembershipInvitation.project_id == ctx.project.id)
                          .order_by(MembershipInvitation.created_at.desc()))
    return [_invitation_out(i) for i in rows]


@router.post("/projects/{slug}/invitations", status_code=201, tags=["projects"])
def create_invitation(body: InvitationIn, ctx: Ctx = Depends(project_access(Role.approver))):
    """초대 생성(approver+). 권한상승 차단: 자기 role 이하만 부여할 수 있다. 토큰 평문은 이 응답에서 1회만 노출된다.

    같은 (project, email) 의 활성 초대가 이미 있으면: 만료된 것은 자동 revoke 후 재발급, 유효한 것은 409.
    """
    target_role = Role(body.role)
    if not has_role(ctx.role, target_role):
        raise HTTPException(403, "자신의 권한보다 높은 역할로는 초대할 수 없다")
    email = body.email.strip().lower()
    if "@" not in email or email.startswith("@") or email.endswith("@"):
        raise HTTPException(422, "이메일 형식이 올바르지 않다")

    active = ctx.db.scalar(select(MembershipInvitation).where(
        MembershipInvitation.project_id == ctx.project.id, MembershipInvitation.email == email,
        MembershipInvitation.accepted_at.is_(None), MembershipInvitation.revoked_at.is_(None)))
    if active is not None:
        if _ensure_aware(active.expires_at) > _now():
            raise HTTPException(409, "이 이메일의 활성 초대가 이미 있다")
        active.revoked_at = _now()   # 만료된 pending 은 자리를 비워 재발급을 허용한다

    token = secrets.token_urlsafe(32)
    inv = MembershipInvitation(
        project_id=ctx.project.id, email=email, role=target_role, invited_by=ctx.principal.subject,
        token_hash=_hash(token), expires_at=_now() + dt.timedelta(days=body.expires_in_days))
    ctx.db.add(inv)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "이 이메일의 활성 초대가 이미 있다")
    audit.record(ctx.db, ctx.principal.subject, "invitation.create", "invitation", inv.id, ctx.project.id,
                 {"email": email, "role": body.role})
    ctx.db.commit()
    # 평문 토큰은 여기서만 노출. 저장·로그엔 해시만 남는다.
    return {**_invitation_out(inv), "token": token}


@router.post("/projects/{slug}/invitations/{invitation_id}/revoke", tags=["projects"])
def revoke_invitation(invitation_id: str, ctx: Ctx = Depends(project_access(Role.approver))):
    inv = ctx.db.get(MembershipInvitation, _uuid(invitation_id, "invitation_id"))
    if inv is None or inv.project_id != ctx.project.id:
        raise HTTPException(404, "초대를 찾을 수 없다")
    if inv.accepted_at is not None:
        raise HTTPException(409, "이미 수락된 초대는 취소할 수 없다")
    if inv.revoked_at is None:
        inv.revoked_at = _now()
        audit.record(ctx.db, ctx.principal.subject, "invitation.revoke", "invitation", inv.id, ctx.project.id, {"email": inv.email})
        ctx.db.commit()
    return _invitation_out(inv)


@router.post("/projects/{slug}/invitations/accept", tags=["projects"])
def accept_invitation(slug: str, body: InvitationAcceptIn, principal=Depends(get_principal), db: Session = Depends(get_db)):
    """초대 수락: 토큰으로 조회 → 수락자의 현재 subject 로 Member 생성. 한 트랜잭션·행잠금으로 멱등 보장.

    인증만 요구하고 프로젝트 멤버십은 요구하지 않는다 — 비멤버를 추가하는 게 초대의 목적이므로, 유효한 토큰 자체가 권한 근거다.
    토큰불일치/취소/프로젝트 불일치=404, 만료=410, 다른 사람이 이미 수락=409. 같은 subject 재수락=멱등 200.
    """
    project = db.scalar(select(Project).where(Project.slug == slug))
    inv = db.scalar(select(MembershipInvitation)
                    .where(MembershipInvitation.token_hash == _hash(body.token))
                    .with_for_update())
    # 토큰이 이 프로젝트의 유효한 초대가 아니면 존재 여부를 흘리지 않고 일괄 404.
    if project is None or inv is None or inv.project_id != project.id or inv.revoked_at is not None:
        raise HTTPException(404, "유효한 초대를 찾을 수 없다")
    subject = principal.subject
    if inv.accepted_at is not None:
        if inv.accepted_by == subject:
            return {"subject": subject, "role": inv.role.value, "already": True}
        raise HTTPException(409, "이미 다른 사용자가 수락한 초대다")
    if _ensure_aware(inv.expires_at) <= _now():
        raise HTTPException(410, "만료된 초대다")

    member = db.scalar(select(Member).where(Member.project_id == inv.project_id, Member.subject == subject))
    if member is None:
        db.add(Member(project_id=inv.project_id, subject=subject, role=inv.role))
    else:
        member.role = inv.role   # 초대가 부여하는 역할로 갱신
    inv.accepted_at, inv.accepted_by = _now(), subject
    audit.record(db, subject, "invitation.accept", "member", subject, inv.project_id,
                 {"invited_email": inv.email, "role": inv.role.value, "invitation_id": str(inv.id)})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "멤버십 생성이 충돌했다")
    return {"subject": subject, "role": inv.role.value, "already": False}


# ----------------------------------------------------------------------------- 영속 검토 큐 (#56)
LOCK_TTL = dt.timedelta(minutes=30)   # 잡은 뒤 이 시간 지나면 다른 사람이 다시 claim 가능(stale 락 해제)


def _queue_out(q: AnnotationQueue) -> dict:
    return {"id": str(q.id), "name": q.name, "description": q.description,
            "score_config_ids": q.score_config_ids or [], "created_at": _iso(q.created_at)}


def _item_out(it: AnnotationQueueItem) -> dict:
    locked_active = it.locked_at is not None and _ensure_aware(it.locked_at) > _now() - LOCK_TTL
    return {"id": str(it.id), "queue_id": str(it.queue_id), "run_id": str(it.run_id), "case_id": it.case_id,
            "status": it.status.value, "priority": it.priority,
            "locked_by": it.locked_by if locked_active else None, "locked_at": _iso(it.locked_at) if locked_active else None,
            "in_progress": locked_active and it.status is AnnotationStatus.pending,
            "completed_by": it.completed_by, "completed_at": _iso(it.completed_at),
            "score": it.score, "note": it.note}


def _validate_config_ids(ctx: Ctx, ids: list[str]) -> list[str]:
    """각 id 가 같은 project 에 속하고 archived 가 아닌 ScoreConfig 인지 검증한다(신뢰 경계). 정규화된 str 목록 반환."""
    out: list[str] = []
    for raw in ids:
        cfg = ctx.db.get(ScoreConfig, _uuid(raw, "score_config_id"))
        if cfg is None or cfg.project_id != ctx.project.id:
            raise HTTPException(404, f"점수 설정을 찾을 수 없다: {raw}")
        if cfg.is_archived:
            raise HTTPException(422, f"보관된(archived) 점수 설정은 큐에 쓸 수 없다: {raw}")
        out.append(str(cfg.id))
    return out


@router.post("/projects/{slug}/queues", status_code=201, tags=["review"])
def create_queue(body: AnnotationQueueIn, ctx: Ctx = Depends(project_access(Role.approver))):
    config_ids = _validate_config_ids(ctx, body.score_config_ids)
    if ctx.db.scalar(select(AnnotationQueue).where(AnnotationQueue.project_id == ctx.project.id, AnnotationQueue.name == body.name)):
        raise HTTPException(409, "같은 이름의 큐가 이미 있다")
    q = AnnotationQueue(project_id=ctx.project.id, name=body.name, description=body.description, score_config_ids=config_ids)
    ctx.db.add(q)
    ctx.db.flush()
    audit.record(ctx.db, ctx.principal.subject, "queue.create", "queue", str(q.id), ctx.project.id, {"name": q.name})
    ctx.db.commit()
    return _queue_out(q)


@router.get("/projects/{slug}/queues", tags=["review"])
def list_queues(ctx: Ctx = Depends(project_access(Role.viewer))):
    rows = ctx.db.scalars(select(AnnotationQueue).where(AnnotationQueue.project_id == ctx.project.id).order_by(AnnotationQueue.created_at))
    out = []
    for q in rows:
        counts = dict(ctx.db.execute(
            select(AnnotationQueueItem.status, func.count()).where(AnnotationQueueItem.queue_id == q.id).group_by(AnnotationQueueItem.status)).all())
        d = _queue_out(q)
        d["pending"] = int(counts.get(AnnotationStatus.pending, 0))
        d["completed"] = int(counts.get(AnnotationStatus.completed, 0))
        out.append(d)
    return out


def _get_queue(ctx: Ctx, queue_id: str) -> AnnotationQueue:
    q = ctx.db.get(AnnotationQueue, _uuid(queue_id, "queue_id"))
    if q is None or q.project_id != ctx.project.id:
        raise HTTPException(404, "큐를 찾을 수 없다")
    return q


@router.post("/projects/{slug}/queues/{queue_id}/populate", tags=["review"])
def populate_queue(queue_id: str, body: QueuePopulateIn, ctx: Ctx = Depends(project_access(Role.approver))):
    """run 의 검토 후보(review.candidates)를 큐에 pending 아이템으로 채운다. 재실행해도 안전(중복 skip)."""
    q = _get_queue(ctx, queue_id)
    run = _get(ctx.db, EvaluationRun, _uuid(body.run_id, "run_id"), ctx.project, "실행")
    if not run.result_summary:
        raise HTTPException(409, "결과가 아직 없는 실행이다")
    existing = {r for r in ctx.db.scalars(
        select(AnnotationQueueItem.case_id).where(AnnotationQueueItem.queue_id == q.id, AnnotationQueueItem.run_id == run.id))}
    added = 0
    for cand in rv.candidates(run.result_summary, body.top):
        if cand["case_id"] in existing:
            continue
        ctx.db.add(AnnotationQueueItem(queue_id=q.id, run_id=run.id, case_id=cand["case_id"],
                                       status=AnnotationStatus.pending, priority=cand.get("priority")))
        added += 1
    audit.record(ctx.db, ctx.principal.subject, "queue.populate", "queue", str(q.id), ctx.project.id,
                 {"run_id": str(run.id), "added": added})
    ctx.db.commit()
    return {"queue_id": str(q.id), "run_id": str(run.id), "added": added, "skipped": len(existing)}


@router.get("/projects/{slug}/queues/{queue_id}/items", tags=["review"])
def list_queue_items(queue_id: str, status: str | None = None, ctx: Ctx = Depends(project_access(Role.viewer))):
    q = _get_queue(ctx, queue_id)
    stmt = select(AnnotationQueueItem).where(AnnotationQueueItem.queue_id == q.id)
    if status is not None:
        try:
            stmt = stmt.where(AnnotationQueueItem.status == AnnotationStatus(status))
        except ValueError:
            raise HTTPException(422, "status 는 pending 또는 completed 여야 한다")
    stmt = stmt.order_by(AnnotationQueueItem.status, AnnotationQueueItem.priority.desc().nullslast(), AnnotationQueueItem.case_id)
    return [_item_out(it) for it in ctx.db.scalars(stmt)]


@router.post("/projects/{slug}/queues/{queue_id}/items/{item_id}/claim", tags=["review"])
def claim_item(queue_id: str, item_id: str, ctx: Ctx = Depends(project_access(Role.evaluator))):
    """원자적 조건부 UPDATE(compare-and-set)로 아이템을 잡는다. 이미 다른 사람이 유효하게 잡고 있으면 409."""
    q = _get_queue(ctx, queue_id)
    iid = _uuid(item_id, "item_id")
    me, now = ctx.principal.subject, _now()
    stale_before = now - LOCK_TTL
    # pending 이고, (락 없음 | 만료됨 | 내가 이미 잡음) 일 때만 성공. rowcount==0 이면 경쟁에서 짐.
    res = ctx.db.execute(
        update(AnnotationQueueItem)
        .where(AnnotationQueueItem.id == iid, AnnotationQueueItem.queue_id == q.id,
               AnnotationQueueItem.status == AnnotationStatus.pending,
               or_(AnnotationQueueItem.locked_at.is_(None),
                   AnnotationQueueItem.locked_at < stale_before,
                   AnnotationQueueItem.locked_by == me))
        .values(locked_by=me, locked_at=now), execution_options={"synchronize_session": False})
    ctx.db.commit()
    ctx.db.expire_all()
    it = ctx.db.get(AnnotationQueueItem, iid)
    if it is None or it.queue_id != q.id:
        raise HTTPException(404, "아이템을 찾을 수 없다")
    if res.rowcount == 0:
        if it.status is AnnotationStatus.completed:
            raise HTTPException(409, "이미 완료된 아이템이다")
        raise HTTPException(409, "다른 사람이 검토 중인 아이템이다")
    return _item_out(it)


@router.post("/projects/{slug}/queues/{queue_id}/items/{item_id}/complete", tags=["review"])
def complete_item(queue_id: str, item_id: str, body: QueueCompleteIn, ctx: Ctx = Depends(project_access(Role.evaluator))):
    """완료 처리. 잡은 사람(locked_by==me)만 가능. 점수는 큐의 score_config 로 검증한다.

    상태 전이는 claim 과 같은 원자적 조건부 UPDATE 로 한다(check-then-write 경쟁 방지). 점수 검증은 쓰기 전에 끝낸다.
    """
    q = _get_queue(ctx, queue_id)
    iid = _uuid(item_id, "item_id")
    it = ctx.db.get(AnnotationQueueItem, iid)
    if it is None or it.queue_id != q.id:
        raise HTTPException(404, "아이템을 찾을 수 없다")
    if it.status is AnnotationStatus.completed:
        raise HTTPException(409, "이미 완료된 아이템이다")

    # --- 점수 검증(쓰기 전에, 부작용 없이) ---
    score_num: float | None = None
    unit_score: float | None = None   # set only when the scale is comparable with the 0..1 rule score (final_decision)
    allowed = set(q.score_config_ids or [])
    if body.config_id is not None:
        if body.config_id not in allowed:
            raise HTTPException(422, "이 큐에 속하지 않은 점수 설정이다")
        cfg = ctx.db.get(ScoreConfig, _uuid(body.config_id, "config_id"))
        if cfg is None or cfg.project_id != ctx.project.id:
            raise HTTPException(404, "점수 설정을 찾을 수 없다")
        try:
            validate_score(cfg, body.score_value)
        except ValueError as e:
            raise HTTPException(422, str(e))
        try:
            score_num = float(body.score_value)
        except (TypeError, ValueError):
            score_num = None   # 범주형 등 숫자가 아닌 점수는 audit·note 에 남는다
        if cfg.data_type is ScoreDataType.boolean:
            unit_score = 1.0 if body.score_value in (True, "true", "1") else 0.0
        elif cfg.data_type is ScoreDataType.numeric and (cfg.min_value, cfg.max_value) == (0, 1):
            unit_score = score_num
    elif allowed:
        raise HTTPException(422, "이 큐는 점수 설정을 요구한다(config_id 를 지정하라)")
    else:
        score_num = unit_score = _as_unit_score(body.score_value)   # config 없는 큐는 0..1 숫자(기존 review 호환)

    # --- 원자적 상태 전이: pending 이고 '내가 잡았거나 락이 없거나 만료됨'일 때만 완료 ---
    me, now = ctx.principal.subject, _now()
    stale_before = now - LOCK_TTL
    res = ctx.db.execute(
        update(AnnotationQueueItem)
        .where(AnnotationQueueItem.id == iid, AnnotationQueueItem.queue_id == q.id,
               AnnotationQueueItem.status == AnnotationStatus.pending,
               or_(AnnotationQueueItem.locked_at.is_(None),
                   AnnotationQueueItem.locked_at < stale_before,
                   AnnotationQueueItem.locked_by == me))
        .values(status=AnnotationStatus.completed, completed_by=me, completed_at=now,
                score=score_num, note=body.note, locked_by=None, locked_at=None),
        execution_options={"synchronize_session": False})
    if res.rowcount == 0:
        ctx.db.rollback()
        cur = ctx.db.get(AnnotationQueueItem, iid)
        if cur is not None and cur.status is AnnotationStatus.completed:
            raise HTTPException(409, "이미 완료된 아이템이다")
        raise HTTPException(409, "다른 사람이 검토 중인 아이템이다")
    run = ctx.db.get(EvaluationRun, it.run_id)
    audit.record(ctx.db, me, "review.score", "review", f"{it.run_id}:{it.case_id}", ctx.project.id,
                 {"queue_id": str(q.id), "item_id": str(it.id), "config_id": body.config_id,
                  "score_value": body.score_value, "note": body.note,
                  **_review_record(run, it.case_id, unit_score, now, it.created_at)})
    ctx.db.commit()
    ctx.db.expire_all()
    return _item_out(ctx.db.get(AnnotationQueueItem, iid))


def _as_unit_score(value) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise HTTPException(422, "점수는 0.0~1.0 숫자여야 한다")
    if n != n or n < 0.0 or n > 1.0:
        raise HTTPException(422, "점수는 0.0~1.0 범위여야 한다")
    return n


# ----------------------------------------------------------------------------- 감사 조회
@router.get("/projects/{slug}/audit", tags=["audit"])
def list_audit(limit: int = 100, offset: int = 0, ctx: Ctx = Depends(project_access(Role.approver))):
    q = select(AuditLog).where(AuditLog.project_id == ctx.project.id).order_by(AuditLog.created_at.desc(), AuditLog.id).limit(min(limit, 500)).offset(offset)
    return [{"id": str(a.id), "at": _iso(a.created_at), "actor": a.actor, "action": a.action, "target_type": a.target_type,
             "target_id": a.target_id, "detail": a.detail} for a in ctx.db.scalars(q)]


# ----------------------------------------------------------------------------- API 키 수명주기 (#60)
# 프로젝트 경계가 아니라 호출자(principal) 기준. 권한 상승 방지(opus 리뷰):
#  - 비관리자는 자기 subject 키만 발급, scope 는 허용목록, DB 키는 platform_admin 미부여.
#  - 폐기는 소유자·관리자만, 타인 키는 404(존재 은폐).
def _apikey_out(k) -> dict:
    """마스킹 표현. token_hash 는 절대 싣지 않는다."""
    return {"id": str(k.id), "subject": k.subject, "masked": f"arg_…{k.display_suffix}", "scope": k.scope,
            "owner_type": k.owner_type.value if hasattr(k.owner_type, "value") else k.owner_type,
            "owner_id": str(k.owner_id) if k.owner_id else None, "org_id": str(k.org_id),
            "created_by": k.created_by, "created_at": _iso(k.created_at), "last_used_at": _iso(k.last_used_at),
            "expires_at": _iso(k.expires_at), "revoked_at": _iso(k.revoked_at),
            "active": k.revoked_at is None and (k.expires_at is None or _ensure_aware(k.expires_at) > _now())}


def _resolve_key_owner(db: Session, body: ApiKeyIn, principal, subject: str):
    """Validate the requested owner and return (owner_type, owner_id, org_id). Raises 422/403 before anything is written.

    user (default): owner is the user row for the key's subject, if one exists (token-file subjects have no row -> None).
    team: needs `project`; the team must be that project's team (same org), and the caller must be platform admin or
    project admin. Team-owned keys are never created for a project without a team."""
    from ..db.models import ApiKeyOwnerType, DEFAULT_ORG_ID, Project, Team, User
    from .auth import has_role
    from .rolecomp import effective_role

    if body.owner_type == "user":
        user = db.scalar(select(User).where(User.subject == subject))
        if body.owner_id and (user is None or str(user.id) != body.owner_id):
            raise HTTPException(422, "owner_type=user 의 owner_id 는 키 주체의 사용자 id 여야 한다")
        project = db.scalar(select(Project).where(Project.slug == body.project)) if body.project else None
        # Same message for missing and inaccessible projects so key creation does not reveal project existence.
        if body.project and (project is None or (not principal.platform_admin and effective_role(db, principal, project)[0] is None)):
            raise HTTPException(422, "프로젝트를 찾을 수 없거나 접근 권한이 없다")
        return ApiKeyOwnerType.user, (user.id if user else None), (project.org_id if project else DEFAULT_ORG_ID)

    if not body.project or not body.owner_id:
        raise HTTPException(422, "owner_type=team 은 project 와 owner_id(팀 id)가 필요하다")
    project = db.scalar(select(Project).where(Project.slug == body.project))
    if project is None and principal.platform_admin:
        raise HTTPException(422, "프로젝트를 찾을 수 없다")
    if not principal.platform_admin:     # missing project looks the same as a forbidden one
        role = effective_role(db, principal, project)[0] if project is not None else None
        if not has_role(role, Role.admin):
            raise HTTPException(403, "팀 소유 키는 플랫폼 관리자 또는 프로젝트 admin 만 발급할 수 있다")
    team_id = _uuid(body.owner_id, "owner_id")
    team = db.get(Team, team_id)
    if team is None or project.team_id != team.id or team.org_id != project.org_id:
        raise HTTPException(422, "owner_id 는 이 프로젝트가 속한 팀(같은 조직)이어야 한다")
    return ApiKeyOwnerType.team, team.id, project.org_id


@router.post("/keys", tags=["keys"], status_code=201)
def create_key(body: ApiKeyIn, request: Request, principal=Depends(get_principal), db: Session = Depends(get_db)):
    from ..db.models import ApiKey
    from .auth import ALLOWED_KEY_SCOPES, generate_token

    # DB 키로 인증한 요청은 새 키를 발급할 수 없다(폐기 우회 방지, opus 리뷰). 파일/세션 주체만 발급 가능.
    if principal.via_db_key:
        raise HTTPException(403, "API 키로 인증된 요청은 새 키를 발급할 수 없습니다. 토큰 파일 또는 세션 인증을 사용하세요.")
    if body.scope not in ALLOWED_KEY_SCOPES:
        raise HTTPException(422, f"scope 는 {ALLOWED_KEY_SCOPES} 중 하나여야 한다")
    # subject 결정: 비관리자는 자기 자신만. 관리자만 타 subject 발급 가능.
    subject = body.subject or principal.subject
    if subject != principal.subject and not principal.platform_admin:
        raise HTTPException(403, "다른 주체의 키는 관리자만 발급할 수 있다")

    owner_type, owner_id, org_id = _resolve_key_owner(db, body, principal, subject)
    token, token_hash, suffix = generate_token()
    expires_at = _now() + dt.timedelta(days=body.expires_in_days) if body.expires_in_days else None
    key = ApiKey(subject=subject, token_hash=token_hash, display_suffix=suffix, scope=body.scope,
                 created_by=principal.subject, expires_at=expires_at,
                 owner_type=owner_type, owner_id=owner_id, org_id=org_id)
    db.add(key)
    db.flush()
    # Single transaction: the key row and its audit row commit together. A future gateway virtual-key call (#45)
    # belongs here, before commit, so a failure rolls the key back instead of leaving an orphan. None exists today:
    # the production gateway (Upstage direct) has no virtual keys.
    audit.record(db, principal.subject, "apikey.create", "api_key", key.id,
                 detail={"name": body.name, "subject": subject, "owner_type": owner_type.value,
                         "owner_id": str(owner_id) if owner_id else None, "org_id": str(org_id)})
    db.commit()
    # 전체 토큰은 여기서 1회만 노출. Cache-Control: no-store 로 중간 캐시 금지.
    out = _apikey_out(key) | {"token": token, "warning": "이 토큰은 지금 한 번만 표시됩니다. 안전한 곳에 보관하세요."}
    return JSONResponse(out, status_code=201, headers={"Cache-Control": "no-store"})


@router.get("/keys", tags=["keys"])
def list_keys(principal=Depends(get_principal), db: Session = Depends(get_db)):
    from ..db.models import ApiKey
    # 자기 키만. 관리자는 전체.
    q = select(ApiKey).order_by(ApiKey.created_at.desc(), ApiKey.id)
    if not principal.platform_admin:
        q = q.where(ApiKey.subject == principal.subject)
    return [_apikey_out(k) for k in db.scalars(q)]


@router.post("/keys/{key_id}/revoke", tags=["keys"])
def revoke_key(key_id: str, principal=Depends(get_principal), db: Session = Depends(get_db)):
    from ..db.models import ApiKey
    key = db.get(ApiKey, _uuid(key_id, "key_id"))
    # 소유자·관리자만. 그 외에는 존재를 숨기려 404.
    if key is None or (key.subject != principal.subject and not principal.platform_admin):
        raise HTTPException(404, "키를 찾을 수 없다")
    if key.revoked_at is None:   # 멱등
        key.revoked_at = _now()
        audit.record(db, principal.subject, "apikey.revoke", "api_key", key.id)
        db.commit()
    return _apikey_out(key)


# ----------------------------------------------------------------------------- 관측 프록시 (#96/#49)
# Grafana 를 띄우지 않고 웹이 Prometheus 를 쓰는 경로. 임의 PromQL 을 받지 않고 고정 패널만 돌린다.
# Prometheus 미구성(ARG_PROMETHEUS_URL 비어 있음)이면 503 으로 "관측 비활성"을 알린다.
@router.get("/observability/panels", tags=["observability"])
def observability_panels(request: Request, principal=Depends(get_principal)):
    """사용 가능한 패널 목록과 기간 옵션. Prometheus 미구성이면 configured=false."""
    configured = bool(getattr(request.app.state.settings, "prometheus_url", ""))
    return {"configured": configured, "panels": obs.panels_catalog(),
            "ranges": list(obs.RANGES.keys()), "default_range": obs.DEFAULT_RANGE}


@router.get("/observability/panels/{panel_id}", tags=["observability"])
async def observability_panel(panel_id: str, request: Request, range: str = obs.DEFAULT_RANGE, principal=Depends(get_principal)):
    """고정 패널 하나를 Prometheus range query 로 돌려준다. PromQL·step·range 상한은 서버가 정한다."""
    base = getattr(request.app.state.settings, "prometheus_url", "")
    if not base:
        raise HTTPException(503, "관측이 구성되지 않았습니다(ARG_PROMETHEUS_URL 미설정)")
    p = obs.panel(panel_id)
    if p is None:
        raise HTTPException(404, "알 수 없는 패널입니다")
    if range not in obs.RANGES:
        raise HTTPException(422, f"range 는 {list(obs.RANGES)} 중 하나여야 합니다")
    span, step = obs.RANGES[range]
    end = _now()
    start = end - dt.timedelta(seconds=span)
    out_series = []
    async with httpx.AsyncClient(timeout=5.0) as client:
        for s in p.series:
            try:
                r = await client.get(f"{base}/api/v1/query_range",
                                      params={"query": s.promql, "start": start.timestamp(),
                                              "end": end.timestamp(), "step": step})
            except httpx.HTTPError:
                raise HTTPException(502, "Prometheus 에 연결할 수 없습니다")
            if r.status_code != 200:
                raise HTTPException(502, "Prometheus 질의 실패")
            body = r.json()
            for res in body.get("data", {}).get("result", []):
                metric = res.get("metric", {})
                label = metric.get("route") or metric.get("decision") or metric.get("status") or s.key
                points = [[float(ts), v] for ts, v in res.get("values", [])]
                out_series.append({"label": label, "points": points})
    return {"panel": p.id, "title": p.title, "unit": p.unit, "range": range, "step": step, "series": out_series}
