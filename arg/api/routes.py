"""ARG API v1 라우트. 모든 쓰기는 audit_log 에 남고, 프로젝트 경계는 deps.project_access 가 지킨다.
upstream(LiteLLM·Langfuse·DeepEval)은 app.state 의 adapter 로만 접근한다."""
from __future__ import annotations

import copy
import datetime as dt
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import compare as cp
from .. import policy as pol
from .. import review as rv
from ..db.models import (AuditLog, Comparison, Dataset, Decision, EvaluationRun, Executor, Member, Policy, Project,
                         ReleaseDecision, Role, RunRef, RunStatus)
from ..executor import RunRequest
from . import audit
from .deps import Ctx, get_db, get_principal, project_access
from .results import slim
from .schemas import (ApprovalIn, ComparisonIn, DatasetIn, DecisionIn, MemberIn, OverrideIn, PolicyIn, ProjectIn,
                      ReviewIn, RunIn, RunResultIn)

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
    return {"id": str(p.id), "slug": p.slug, "name": p.name, "created_at": _iso(p.created_at)}


def dataset_out(d: Dataset) -> dict:
    return {"id": str(d.id), "name": d.name, "version": d.version, "digest": d.digest, "n_cases": d.n_cases,
            "source_uri": d.source_uri, "approved": d.approved, "approved_by": d.approved_by, "approved_at": _iso(d.approved_at),
            "approval_evidence": d.approval_evidence}


def policy_out(p: Policy) -> dict:
    return {"id": str(p.id), "name": p.name, "version": p.version, "git_ref": p.git_ref, "spec": p.spec,
            "thresholds_approved": p.thresholds_approved, "thresholds_approved_by": p.thresholds_approved_by,
            "thresholds_approved_at": _iso(p.thresholds_approved_at)}


def run_out(r: EvaluationRun, with_result: bool = False) -> dict:
    out = {"id": str(r.id), "ref": r.ref.value, "model": r.model, "prompt_id": r.prompt_id, "repeats": r.repeats, "judge": r.judge,
           "status": r.status.value, "executor": r.executor.value, "job_name": r.job_name, "dataset_id": str(r.dataset_id) if r.dataset_id else None,
           "requested_by": r.requested_by, "started_at": _iso(r.started_at), "finished_at": _iso(r.finished_at),
           "artifact_uri": r.artifact_uri, "error": r.error,
           "summary": (r.result_summary or {}).get("summary") if r.result_summary else None}
    if with_result:
        out["result"] = r.result_summary
    return out


def decision_out(d: ReleaseDecision) -> dict:
    return {"id": str(d.id), "comparison_id": str(d.comparison_id), "decision": d.decision.value, "reasons": d.reasons,
            "decided_by": d.decided_by, "overridden_by": d.overridden_by, "override_reason": d.override_reason,
            "effective_decision": "pass" if d.overridden_by else d.decision.value, "created_at": _iso(d.created_at)}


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
    p = Project(slug=body.slug, name=body.name)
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
        q = q.join(Member, Member.project_id == Project.id).where(Member.subject == principal.subject)
    return [project_out(p) for p in db.scalars(q)]


@router.get("/projects/{slug}", tags=["projects"])
def get_project(ctx: Ctx = Depends(project_access(Role.viewer))):
    return {**project_out(ctx.project), "my_role": ctx.role.value}


@router.get("/projects/{slug}/members", tags=["projects"])
def list_members(ctx: Ctx = Depends(project_access(Role.admin))):
    return [{"subject": m.subject, "role": m.role.value} for m in ctx.db.scalars(select(Member).where(Member.project_id == ctx.project.id))]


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
    audit.record(ctx.db, ctx.principal.subject, "dataset.approve", "dataset", d.id, ctx.project.id, {"digest": d.digest, "evidence": body.evidence})
    ctx.db.commit()
    return dataset_out(d)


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


@router.post("/projects/{slug}/policies/{policy_id}/approve-thresholds", tags=["policies"])
def approve_thresholds(policy_id: str, body: ApprovalIn, ctx: Ctx = Depends(project_access(Role.approver))):
    p = _get(ctx.db, Policy, _uuid(policy_id, "policy_id"), ctx.project, "정책")
    p.thresholds_approved, p.thresholds_approved_by, p.thresholds_approved_at = True, ctx.principal.subject, _now()
    audit.record(ctx.db, ctx.principal.subject, "policy.approve_thresholds", "policy", p.id, ctx.project.id, {"evidence": body.evidence})
    ctx.db.commit()
    return policy_out(p)


# ----------------------------------------------------------------------------- 평가 실행
@router.get("/projects/{slug}/runs", tags=["runs"])
def list_runs(limit: int = 50, offset: int = 0, ctx: Ctx = Depends(project_access(Role.viewer))):
    q = select(EvaluationRun).where(EvaluationRun.project_id == ctx.project.id).order_by(EvaluationRun.created_at.desc()).limit(min(limit, 200)).offset(offset)
    return [run_out(r) for r in ctx.db.scalars(q)]


@router.get("/projects/{slug}/runs/{run_id}", tags=["runs"])
def get_run(run_id: str, include_result: bool = False, ctx: Ctx = Depends(project_access(Role.viewer))):
    return run_out(_get(ctx.db, EvaluationRun, _uuid(run_id, "run_id"), ctx.project, "실행"), with_result=include_result)


@router.post("/projects/{slug}/runs", status_code=202, tags=["runs"])
def submit_run(body: RunIn, request: Request, ctx: Ctx = Depends(project_access(Role.evaluator))):
    ds = _get(ctx.db, Dataset, _uuid(body.dataset_id, "dataset_id"), ctx.project, "데이터셋")
    pid = _get(ctx.db, Policy, _uuid(body.policy_id, "policy_id"), ctx.project, "정책").id if body.policy_id else None
    warnings = []
    gw = request.app.state.model_gateway
    if gw.configured and not gw.price_registered(body.model):
        warnings.append(f"모델 {body.model} 의 가격이 등록되어 있지 않아 비용이 '미측정'으로 기록된다")
    ex = request.app.state.executor
    run = EvaluationRun(project_id=ctx.project.id, dataset_id=ds.id, policy_id=pid, ref=RunRef(body.ref), model=body.model,
                        prompt_id=body.prompt_id, repeats=body.repeats, judge=body.judge, status=RunStatus.queued,
                        executor=Executor(ex.name) if ex.name in {e.value for e in Executor} else Executor.ci, requested_by=ctx.principal.subject)
    ctx.db.add(run)
    ctx.db.flush()
    try:
        run.job_name = ex.submit(RunRequest(str(run.id), ctx.project.slug, body.ref, body.model, body.prompt_id, body.repeats, body.judge,
                                            ds.name, ds.version, ds.source_uri))
        if ex.name != "noop":
            run.status, run.started_at = RunStatus.running, _now()
    except Exception as e:   # 실행기 오류는 요청 전체를 실패시키지 않고 실행 레코드에 남긴다(내부 오류 문자열은 길이만 제한)
        run.status, run.error, run.finished_at = RunStatus.failed, f"실행기 오류: {type(e).__name__}: {str(e)[:300]}", _now()
    audit.record(ctx.db, ctx.principal.subject, "run.submit", "run", run.id, ctx.project.id,
                 {"model": body.model, "prompt_id": body.prompt_id, "repeats": body.repeats, "dataset": ds.digest})
    ctx.db.commit()
    return {**run_out(run), "warnings": warnings}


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
    return run_out(run)


@router.post("/projects/{slug}/runs/{run_id}/result", tags=["runs"])
def upload_result(run_id: str, body: RunResultIn, ctx: Ctx = Depends(project_access(Role.evaluator))):
    """CI 또는 일회성 Job 이 결과를 올린다. 형식이 틀리면 실행을 failed 로 기록하고 422 를 돌려준다(결과 형식 오류는 항상 차단)."""
    from ..adapter import validate
    run = _get(ctx.db, EvaluationRun, _uuid(run_id, "run_id"), ctx.project, "실행")
    if run.status in {RunStatus.cancelled, RunStatus.succeeded}:
        raise HTTPException(409, f"이미 {run.status.value} 상태라 결과를 받을 수 없다")
    if body.status == "failed":
        run.status, run.error, run.finished_at = RunStatus.failed, (body.error or "평가 실행 실패")[:2000], _now()
        audit.record(ctx.db, ctx.principal.subject, "run.result_failed", "run", run.id, ctx.project.id, {"error": (body.error or "")[:200]})
        ctx.db.commit()
        return run_out(run)
    if not body.result:
        raise HTTPException(422, "status=succeeded 에는 result 가 필요하다")
    try:
        validate(body.result)
    except Exception as e:
        run.status, run.error, run.finished_at = RunStatus.failed, f"결과 형식 오류: {str(e)[:300]}", _now()
        audit.record(ctx.db, ctx.principal.subject, "run.result_invalid", "run", run.id, ctx.project.id)
        ctx.db.commit()
        raise HTTPException(422, "결과가 arg-result 스키마에 맞지 않아 실행을 실패로 기록했다")
    run.result_summary = slim(body.result)
    run.status, run.artifact_uri, run.finished_at, run.error = RunStatus.succeeded, body.artifact_uri, _now(), None
    audit.record(ctx.db, ctx.principal.subject, "run.result", "run", run.id, ctx.project.id, {"cases": len(body.result.get("cases", []))})
    ctx.db.commit()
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
    c = Comparison(project_id=ctx.project.id, base_run_id=base.id, head_run_id=head.id, result=result)
    ctx.db.add(c)
    ctx.db.flush()
    audit.record(ctx.db, ctx.principal.subject, "comparison.create", "comparison", c.id, ctx.project.id, {"base": str(base.id), "head": str(head.id)})
    ctx.db.commit()
    return {"id": str(c.id), "base_run_id": str(base.id), "head_run_id": str(head.id), "result": result}


def _comparison(ctx: Ctx, comparison_id: str) -> Comparison:
    return _get(ctx.db, Comparison, _uuid(comparison_id, "comparison_id"), ctx.project, "비교")


@router.get("/projects/{slug}/comparisons", tags=["comparisons"])
def list_comparisons(limit: int = 50, ctx: Ctx = Depends(project_access(Role.viewer))):
    q = select(Comparison).where(Comparison.project_id == ctx.project.id).order_by(Comparison.created_at.desc()).limit(min(limit, 200))
    return [{"id": str(c.id), "base_run_id": str(c.base_run_id), "head_run_id": str(c.head_run_id), "created_at": _iso(c.created_at),
             "summary": c.result.get("summary"), "comparable": c.result.get("comparison", {}).get("comparability", {}).get("comparable")}
            for c in ctx.db.scalars(q)]


@router.get("/projects/{slug}/comparisons/{comparison_id}", tags=["comparisons"])
def get_comparison(comparison_id: str, ctx: Ctx = Depends(project_access(Role.viewer))):
    c = _comparison(ctx, comparison_id)
    return {"id": str(c.id), "base_run_id": str(c.base_run_id), "head_run_id": str(c.head_run_id), "result": c.result}


# ----------------------------------------------------------------------------- release 결정
def _effective_policy(ctx: Ctx, policy_row: Policy, comparison: Comparison) -> pol.Policy:
    """정책 spec 의 approval 블록은 무시하고 **DB 의 승인 상태**를 원본으로 쓴다(데이터셋 승인 + threshold 승인)."""
    spec = copy.deepcopy(policy_row.spec)
    digest = ((comparison.result.get("head") or {}).get("dataset") or {}).get("digest")
    approved_ds = ctx.db.scalar(select(Dataset).where(Dataset.project_id == ctx.project.id, Dataset.digest == digest, Dataset.approved.is_(True))) if digest else None
    spec["approval"] = {"dataset_digest": digest if approved_ds else None, "thresholds_approved": bool(policy_row.thresholds_approved)}
    return pol.load(spec)


@router.post("/projects/{slug}/comparisons/{comparison_id}/decision", status_code=201, tags=["decisions"])
def create_decision(comparison_id: str, body: DecisionIn, ctx: Ctx = Depends(project_access(Role.evaluator))):
    c = _comparison(ctx, comparison_id)
    pr = _get(ctx.db, Policy, _uuid(body.policy_id, "policy_id"), ctx.project, "정책")
    out = pol.decide(c.result, _effective_policy(ctx, pr, c))
    d = ReleaseDecision(comparison_id=c.id, policy_id=pr.id, decision=Decision(out["decision"]), reasons=out["reasons"], decided_by=ctx.principal.subject)
    ctx.db.add(d)
    ctx.db.flush()
    audit.record(ctx.db, ctx.principal.subject, "decision.create", "decision", d.id, ctx.project.id, {"decision": out["decision"], "comparison": str(c.id)})
    ctx.db.commit()
    return {**decision_out(d), "exit_code": out["exit_code"], "approved": out["approved"]}


@router.get("/projects/{slug}/comparisons/{comparison_id}/decisions", tags=["decisions"])
def list_decisions(comparison_id: str, ctx: Ctx = Depends(project_access(Role.viewer))):
    c = _comparison(ctx, comparison_id)
    return [decision_out(d) for d in ctx.db.scalars(select(ReleaseDecision).where(ReleaseDecision.comparison_id == c.id).order_by(ReleaseDecision.created_at.desc()))]


def _overridable(d: ReleaseDecision) -> bool:
    """승인 부재(not_ready)·비교 불가·형식 오류·필수 지표 누락은 override 할 수 없다. 승인된 threshold 위반(fail/warn)만 가능하다."""
    if d.decision not in (Decision.fail, Decision.warn):
        return False
    for r in d.reasons:
        if r["severity"] == "fail" and r["enforced"] and not (r["rule"].startswith("metric.") and "누락" not in r["message"]):
            return False
    return True


@router.post("/projects/{slug}/decisions/{decision_id}/override", tags=["decisions"])
def override_decision(decision_id: str, body: OverrideIn, ctx: Ctx = Depends(project_access(Role.approver))):
    d = ctx.db.get(ReleaseDecision, _uuid(decision_id, "decision_id"))
    if d is None or ctx.db.get(Comparison, d.comparison_id).project_id != ctx.project.id:
        raise HTTPException(404, "결정을 찾을 수 없다")
    if not _overridable(d):
        raise HTTPException(409, "이 결정은 override 할 수 없다(승인 부재·비교 불가·형식 오류·필수 지표 누락은 원인을 해결해야 한다)")
    d.overridden_by, d.override_reason = ctx.principal.subject, body.reason
    audit.record(ctx.db, ctx.principal.subject, "decision.override", "decision", d.id, ctx.project.id, {"reason": body.reason, "original": d.decision.value})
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


@router.post("/projects/{slug}/runs/{run_id}/review/{case_id}", tags=["review"])
def review_case(run_id: str, case_id: str, body: ReviewIn, ctx: Ctx = Depends(project_access(Role.evaluator))):
    run = _get(ctx.db, EvaluationRun, _uuid(run_id, "run_id"), ctx.project, "실행")
    known = {c["case_id"] for c in (run.result_summary or {}).get("cases", [])}
    if case_id not in known:
        raise HTTPException(404, "이 실행에 없는 케이스다")
    audit.record(ctx.db, ctx.principal.subject, "review.score", "review", f"{run.id}:{case_id}", ctx.project.id, {"score": body.score, "note": body.note})
    ctx.db.commit()
    return {"run_id": str(run.id), "case_id": case_id, "score": body.score, "reviewer": ctx.principal.subject}


# ----------------------------------------------------------------------------- 감사 조회
@router.get("/projects/{slug}/audit", tags=["audit"])
def list_audit(limit: int = 100, offset: int = 0, ctx: Ctx = Depends(project_access(Role.approver))):
    q = select(AuditLog).where(AuditLog.project_id == ctx.project.id).order_by(AuditLog.created_at.desc(), AuditLog.id).limit(min(limit, 500)).offset(offset)
    return [{"id": str(a.id), "at": _iso(a.created_at), "actor": a.actor, "action": a.action, "target_type": a.target_type,
             "target_id": a.target_id, "detail": a.detail} for a in ctx.db.scalars(q)]
