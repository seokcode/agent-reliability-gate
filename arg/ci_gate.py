"""Evaluate a pull request's real change in CI and record the decision on the ARG server (#193).

The CI job runs `arg run` on the PR's base checkout and on its head checkout (so prompt/code changes in the PR are
what is measured), then this module uploads both results as external runs (execute=false), creates the comparison
and the release decision on the server (approval state, audit and override live there) and writes the gate JSON +
PR comment. Only an ARG API token is needed here; model keys stay in the CI job's own environment.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Callable

from . import summary_score as _summary

Http = Callable[[str, str, dict | None], tuple[int, dict | list]]


class CiGateError(RuntimeError):
    pass


def http_client(api: str, token: str, timeout: int = 60) -> Http:
    base = api.rstrip("/")

    def call(method: str, path: str, body: dict | None) -> tuple[int, dict | list]:
        req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode("utf-8"),
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                                              "User-Agent": "arg-ci-gate"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except ValueError:
                return e.code, {"detail": f"HTTP {e.code}"}
    return call


def _ok(code: int, body, what: str, expect=(200, 201, 202)):
    if code not in expect:
        detail = body.get("detail") if isinstance(body, dict) else body
        raise CiGateError(f"{what} 실패: HTTP {code} {str(detail)[:300]}")
    return body


def _external_run(http: Http, project: str, dataset_id: str, ref: str, doc: dict) -> str:
    agent = doc["run"]["agent"]
    body = {"dataset_id": dataset_id, "ref": ref, "model": agent["model"], "prompt_id": agent.get("prompt_id") or "unknown",
            "repeats": int(doc["run"]["repeats"]), "execute": False}
    judge = (doc["run"].get("evaluator") or {}).get("judge_model")
    if judge:
        body["judge"] = judge
    run = _ok(*http("POST", f"/v1/projects/{project}/runs", body), f"{ref} 실행 예약")
    _ok(*http("POST", f"/v1/projects/{project}/runs/{run['id']}/result", {"status": "succeeded", "result": doc}), f"{ref} 결과 업로드")
    return run["id"]


def evaluate(http: Http, project: str, dataset_id: str, policy_id: str, base_doc: dict, head_doc: dict) -> dict:
    """Upload base/head, compare and decide on the server. Returns the server decision plus ids."""
    base_id = _external_run(http, project, dataset_id, "base", base_doc)
    head_id = _external_run(http, project, dataset_id, "head", head_doc)
    cmp_ = _ok(*http("POST", f"/v1/projects/{project}/comparisons", {"base_run_id": base_id, "head_run_id": head_id}), "비교")
    dec = _ok(*http("POST", f"/v1/projects/{project}/comparisons/{cmp_['id']}/decision", {"policy_id": policy_id}), "결정")
    comparison = (cmp_.get("result") or {}).get("comparison") or {}
    return {"decision": dec["decision"], "exit_code": dec.get("exit_code", 1), "mode": dec.get("mode", "enforce"), "approved": dec.get("approved"),
            "reasons": dec.get("reasons", []), "policy": {"name": "server", "version": None},
            "ids": {"base_run": base_id, "head_run": head_id, "comparison": cmp_["id"], "decision": dec["id"]},
            "comparison": {"comparable": (comparison.get("comparability") or {}).get("comparable"),
                           "delta": comparison.get("delta", []), "advisory": comparison.get("advisory", [])}}


_ROWS = ("correctness", "correctness_macro", "safety", "evidence", "evidence_combined", "format_compliance", "tokens", "cost")
_UNIT = {"pp": "%p", "pct": "%"}


def _num(v) -> str:
    return "—" if v is None else f"{v:.4g}"


def _change(row: dict) -> str:
    ch = row.get("change")
    return "—" if ch is None else f"{ch:+.2f}{_UNIT.get(row.get('change_kind'), '')}"


def _noise(v) -> str:
    return {True: "예", False: "아니오"}.get(v, "—")


def markdown(res: dict, api_url: str, project: str, base_sha: str, head_sha: str) -> str:
    icon = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "not_ready": "NOT READY"}[res["decision"]]
    L = [f"**ARG PR 평가: {icon}** — 이 PR 의 base `{base_sha[:7]}` 와 head `{head_sha[:7]}` 를 각각 실행해 비교했다(서버 결정 `{res['ids']['decision'][:8]}`).", ""]
    if res.get("mode") == "observe":
        L += [f"> 관찰 모드: 실제 결정은 **{icon}** 이지만 병합을 차단하지 않고 기록만 한다.", ""]
    score = _summary.line(_summary.summary(res["comparison"]["delta"]))
    if score:
        L += [score, ""]
    rows = {r["name"]: r for r in res["comparison"]["delta"] if r.get("name") in _ROWS}
    if rows:
        L += ["| 지표 | base | head | 변화 | 흔들림 안 |", "|---|---|---|---|---|"]
        for k in _ROWS:
            r = rows.get(k)
            if r:
                L.append(f"| {k} | {_num(r.get('base'))} | {_num(r.get('head'))} | {_change(r)} | {_noise(r.get('within_noise'))} |")
    enforced = [r for r in res["reasons"] if r.get("enforced", True)]
    if enforced:
        L += ["", "**사유**", ""] + [f"- [{r['severity']}] `{r['rule']}` {r['message']}" for r in enforced]
    if res["comparison"]["advisory"]:
        L += ["", "<details><summary>참고</summary>", ""] + [f"- {a}" for a in res["comparison"]["advisory"]] + ["", "</details>"]
    L += ["", f"_서버: {api_url} · 프로젝트 `{project}` · 예외 승인은 approver 가 서버에서 사유와 함께 한다(docs/operations.md)._"]
    return "\n".join(L)
