"""웹훅 이벤트 처리(계획서 4.3). 순서: 중복 -> 이벤트 종류 -> 실패 확인 -> PR 확인 -> 설치 토큰 -> 실패 job 로그 -> 마스킹 -> 모델 사전 검증 ->
분류 -> 저장 -> PR 코멘트 1개 갱신 -> 전달 처리 기록.

결정 대기 D-1(fork PR 에서 온 실패에 코멘트를 게시할지)은 설정값 `fork_comment` 로 두고 기본은 **게시하지 않음**(분류·저장은 한다). 이 기본값은 임시이며
테스트 때 사용자와 정한다. 예외가 나면 전달을 처리된 것으로 기록하지 않아 GitHub 의 재전송으로 다시 처리된다.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from . import comment as _comment
from . import logs as _logs
from .classify import classify as _classify
from .webhook import Delivery

FAIL_CONCLUSIONS = ("failure", "timed_out")


@dataclass
class AppSettings:
    model: str = "solar-pro4"
    cross_model: str | None = "gpt-6-luna"
    fork_comment: bool = False                 # D-1 임시 기본값
    dashboard_base: str = ""                   # 예: https://arg.example.com
    max_jobs: int = 5                          # 한 실행에서 분류할 실패 job 수 상한
    preflight: bool = True
    labels: list[str] | None = None

    @staticmethod
    def from_env(env=None) -> "AppSettings":
        env = os.environ if env is None else env
        return AppSettings(model=env.get("ARG_GITHUB_APP_MODEL", "solar-pro4"),
                           cross_model=(env.get("ARG_GITHUB_APP_CROSS_MODEL", "gpt-6-luna") or None),
                           fork_comment=env.get("ARG_GITHUB_APP_FORK_COMMENT") == "1", dashboard_base=env.get("ARG_PUBLIC_ORIGIN", ""),
                           max_jobs=int(env.get("ARG_GITHUB_APP_MAX_JOBS", "5")), preflight=env.get("ARG_PREFLIGHT", "on") != "off")


@dataclass
class Handler:
    store: object
    tokens: object                  # .token(installation_id) -> str
    client: object                  # GitHubClient
    llm: object                     # (model, prompt) -> text
    settings: AppSettings = field(default_factory=AppSettings)
    preflight_fn: object = None     # (roles) -> report 또는 PreflightError. None 이면 arg.preflight.ensure

    # ------------------------------------------------------------------ 진입점
    def handle(self, d: Delivery) -> dict:
        if self.store.seen(d.delivery_id):
            return {"outcome": "duplicate"}
        if d.event == "installation":
            out = self._installation(d)
        elif d.event == "workflow_run":
            out = self._workflow_run(d)
        elif d.event == "ping":
            out = {"outcome": "pong"}
        else:
            out = {"outcome": "ignored_event", "event": d.event}
        self.store.mark(d.delivery_id, d.event, out["outcome"])
        return out

    # ------------------------------------------------------------------ installation
    def _installation(self, d: Delivery) -> dict:
        p = d.payload
        inst = p.get("installation") or {}
        action = p.get("action")
        if not inst.get("id"):
            return {"outcome": "ignored_event"}
        login = (inst.get("account") or {}).get("login", "")
        self.store.upsert_installation(int(inst["id"]), login, suspended=(action in ("suspend", "deleted")))
        return {"outcome": f"installation_{action}"}

    # ------------------------------------------------------------------ workflow_run
    def _workflow_run(self, d: Delivery) -> dict:
        p = d.payload
        run = p.get("workflow_run") or {}
        if p.get("action") != "completed" or run.get("conclusion") not in FAIL_CONCLUSIONS:
            return {"outcome": "not_failed"}
        repo = (p.get("repository") or {}).get("full_name") or ""
        inst_id = (p.get("installation") or {}).get("id")
        if not repo or not inst_id:
            return {"outcome": "ignored_event"}
        inst = self.store.installation(int(inst_id))
        if inst is None:
            self.store.upsert_installation(int(inst_id), (p.get("repository") or {}).get("owner", {}).get("login", ""))
            inst = self.store.installation(int(inst_id))
        if inst and inst.get("suspended"):
            return {"outcome": "installation_suspended"}
        run_id = int(run["id"])
        token = self.tokens.token(int(inst_id))
        pr = self._pr_number(run, repo, token)
        is_fork = self._is_fork(run, repo)
        jobs = self.client.failed_jobs(repo, run_id, token)[: self.settings.max_jobs]
        if not jobs:
            return {"outcome": "no_failed_jobs"}
        warnings: list[str] = []
        results: list[dict] = []
        pre_failed = None
        if self.settings.preflight:
            try:
                rep = self._preflight()
                warnings = rep.get("warnings", [])
            except Exception as e:                      # PreflightError 포함: 멈춤 사유를 코멘트에 적는다
                pre_failed = str(e).splitlines()[-1][:300] if str(e) else "모델 사전 검증 실패"
        for j in jobs:
            raw = self.client.job_log(repo, int(j["id"]), token)
            masked = _logs.prepare(raw)
            rec = {"installation_id": int(inst_id), "project_id": (inst or {}).get("project_id"), "repo_full_name": repo,
                   "pr_number": pr, "run_id": run_id, "job_id": int(j["id"]), "job_name": j.get("name", ""), "head_sha": run.get("head_sha"),
                   "log_masked": masked}
            if pre_failed:
                res = {"label": None, "evidence": pre_failed, "status": "model_check_failed", "human_review_needed": False, "cross_reasons": []}
                rec.update(label=None, status="model_check_failed", classification=res, human_review_needed=False)
            else:
                c = _classify(masked, self.llm, self.settings.model, self.settings.cross_model, self.settings.labels)
                st = "ok" if c["label"] else "not_classified"
                rec.update(label=c["label"], status=st, classification={k: v for k, v in c.items() if k != "evidence"} | {"evidence": c["evidence"][:600]},
                           human_review_needed=c["human_review_needed"])
                res = c
            results.append({**res, "job_name": rec["job_name"], "status": rec["status"]})
            self.store.save_failure(rec)
        out = {"outcome": "classified", "jobs": len(results), "pr": pr, "fork": is_fork, "commented": False}
        if pr is None:
            out["outcome"] = "classified_no_pr"
            return out
        if is_fork and not self.settings.fork_comment:
            out["comment_skipped"] = "fork PR 은 코멘트를 게시하지 않는다(D-1 임시 기본값)"
            return out
        url = f"{self.settings.dashboard_base.rstrip('/')}/github/failures?repo={repo}&pr={pr}" if self.settings.dashboard_base else None
        body = _comment.build(results, url, warnings)
        cid = self.client.upsert_comment(repo, pr, body, token, self.store.comment_id_for(repo, pr))
        for j in jobs:
            self.store.save_failure({"run_id": run_id, "job_id": int(j["id"]), "repo_full_name": repo, "comment_id": cid})
        out.update(commented=True, comment_id=cid)
        return out

    # ------------------------------------------------------------------ 보조
    def _preflight(self) -> dict:
        roles = {"classify": self.settings.model, "cross": self.settings.cross_model}
        if self.preflight_fn is not None:
            return self.preflight_fn(roles)
        from .. import preflight
        return preflight.ensure(roles)

    def _pr_number(self, run: dict, repo: str, token: str) -> int | None:
        prs = run.get("pull_requests") or []
        if prs:
            return int(prs[0]["number"])
        sha = run.get("head_sha")
        if sha:
            nums = self.client.pulls_for_commit(repo, sha, token)
            return nums[0] if nums else None
        return None

    @staticmethod
    def _is_fork(run: dict, repo: str) -> bool:
        hr = (run.get("head_repository") or {}).get("full_name")
        return bool(hr) and hr != repo
