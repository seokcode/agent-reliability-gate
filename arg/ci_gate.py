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
from .compare import judge_divergence

Http = Callable[[str, str, dict | None], tuple[int, dict | list]]


class CiGateError(RuntimeError):
    pass


class ServerSkew(CiGateError):
    """서버 이미지가 이 코드와 다른 버전이라 결과를 받지 못하는 경우. PR 내용의 문제가 아니라 배포 상태의 문제다."""


def preflight(http: "Http", docs: list[dict]) -> None:
    """업로드 전에 (1) 결과 문서가 로컬 스키마에 맞는지 (2) 서버가 같은 스키마를 쓰는지 확인한다.
    (1) 이 틀리면 PR 쪽 문제(CiGateError), (1) 은 맞는데 (2) 가 다르면 서버 재배포가 필요한 상태(ServerSkew)로 구분해 알린다."""
    from . import adapter
    for d in docs:
        try:
            adapter.validate(d)
        except Exception as e:
            raise CiGateError(f"결과 문서가 이 저장소의 arg-result 스키마에 맞지 않는다: {str(e)[:300]}") from e
    try:
        code, body = http("GET", "/healthz", None)
    except Exception:
        return
    server = body.get("result_schema") if code == 200 and isinstance(body, dict) else None
    local = adapter.schema_digest()
    if server and server != local:
        raise ServerSkew(f"서버가 쓰는 결과 스키마({server})가 이 저장소({local})와 다르다. 서버 이미지를 이 커밋 이후 버전으로 재배포해야 한다")


def _explain_422(what: str, code: int) -> str:
    return (" — 결과가 이 저장소 스키마에는 맞는데 서버가 거절했다면 서버 이미지가 이 코드보다 오래된 것이다(서버 /healthz 의 result_schema 가 "
            "없거나 다름). 서버 재배포가 필요하다") if code == 422 and "업로드" in what else ""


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
        raise CiGateError(f"{what} 실패: HTTP {code} {str(detail)[:300]}{_explain_422(what, code)}")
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
    preflight(http, [base_doc, head_doc])
    base_id = _external_run(http, project, dataset_id, "base", base_doc)
    head_id = _external_run(http, project, dataset_id, "head", head_doc)
    cmp_ = _ok(*http("POST", f"/v1/projects/{project}/comparisons", {"base_run_id": base_id, "head_run_id": head_id}), "비교")
    dec = _ok(*http("POST", f"/v1/projects/{project}/comparisons/{cmp_['id']}/decision", {"policy_id": policy_id}), "결정")
    comparison = (cmp_.get("result") or {}).get("comparison") or {}
    return {"decision": dec["decision"], "exit_code": dec.get("exit_code", 1), "mode": dec.get("mode", "enforce"), "approved": dec.get("approved"),
            "requires_approval": bool(dec.get("requires_approval")), "improvement": dec.get("improvement"),
            "judge_reliability": dec.get("judge_reliability"), "judge_divergence": judge_divergence(head_doc),
            "reasons": dec.get("reasons", []), "policy": dec.get("policy") or {"name": "server", "version": None},
            "ids": {"base_run": base_id, "head_run": head_id, "comparison": cmp_["id"], "decision": dec["id"]},
            "comparison": {"comparable": (comparison.get("comparability") or {}).get("comparable"),
                           "delta": comparison.get("delta", []), "advisory": comparison.get("advisory", []),
                           "versions": _versions((cmp_.get("result") or {}).get("head") or {})}}


def _versions(head: dict) -> dict:
    ev = head.get("evaluator") or {}
    return {"dataset_digest": (head.get("dataset") or {}).get("digest"), "judge_model": ev.get("judge_model"),
            "judge_prompt_digest": ev.get("judge_prompt_digest")}


_ROWS = ("correctness", "correctness_macro", "safety", "evidence", "evidence_combined", "format_compliance", "tokens", "cost")
_UNIT = {"pp": "%p", "pct": "%"}


def _num(v) -> str:
    return "—" if v is None else f"{v:.4g}"


def _change(row: dict) -> str:
    ch = row.get("change")
    return "—" if ch is None else f"{ch:+.2f}{_UNIT.get(row.get('change_kind'), '')}"


def _noise(row: dict) -> str:
    """흔들림(노이즈) 크기를 숫자로 보인다(#335). 판단은 정책이 하고, 여기서는 검토자가 가중치를 판단할 수 있게 크기만 보인다."""
    tol = row.get("noise_tolerance")
    inside = {True: "안", False: "밖"}.get(row.get("within_noise"), "")
    if tol is None:
        return inside or ("편차 미상" if row.get("change") is not None else "—")
    note = ", ".join(x for x in (inside, "편차 미상" if row.get("noise_status") == "unknown" else "") if x)
    width = f"±{tol:.2f}{_UNIT.get(row.get('change_kind'), '')}"
    return f"{width} ({note})" if note else width


def markdown(res: dict, api_url: str, project: str, base_sha: str, head_sha: str) -> str:
    icon = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "not_ready": "NOT READY"}[res["decision"]]
    L = [f"**ARG PR 평가: {icon}** — 이 PR 의 base `{base_sha[:7]}` 와 head `{head_sha[:7]}` 를 각각 실행해 비교했다(서버 결정 `{res['ids']['decision'][:8]}`).", ""]
    if res.get("mode") == "observe":
        L += [f"> 관찰 모드: 실제 결정은 **{icon}** 이지만 병합을 차단하지 않고 기록만 한다.", ""]
    if res.get("requires_approval"):
        L += ["> 승인 대기: 팀 정책이 이 경고는 approver 가 사유와 함께 승인해야 통과하도록 정했다(on_warn: require_approval).", ""]
    imp = res.get("improvement") or {}
    if imp.get("applied"):
        L += [f"> **{imp['label']}**: " + "; ".join(imp.get("reasons") or []) + " (팀 정책의 improvement 기준)", ""]
    score = _summary.line(_summary.summary(res["comparison"]["delta"]))
    if score:
        L += [score, ""]
    rows = {r["name"]: r for r in res["comparison"]["delta"] if r.get("name") in _ROWS}
    if rows:
        L += ["| 지표 | base | head | 변화 | 흔들림 허용 폭 |", "|---|---|---|---|---|"]
        for k in _ROWS:
            r = rows.get(k)
            if r:
                L.append(f"| {k} | {_num(r.get('base'))} | {_num(r.get('head'))} | {_change(r)} | {_noise(r)} |")
        for r in res["comparison"]["delta"]:
            if r.get("declared"):
                nm = (r.get("n_not_measured") or {}).get("head")
                L.append(f"| {r['name']} (평가 템플릿) | {_num(r.get('base'))} | {_num(r.get('head'))} | {_change(r)} | 절대 기준" + (f", 미측정 {nm}건" if nm else "") + " |")
    jr = res.get("judge_reliability")
    if jr:
        L += ["", judge_line(jr)]
    jd = res.get("judge_divergence") or {}
    if jd.get("n"):
        L += ["", divergence_line(jd, project, res["ids"]["comparison"])]
    enforced = [r for r in res["reasons"] if r.get("enforced", True)]
    if enforced:
        from .policy import KIND_LABEL
        L += ["", "**사유**", ""] + [f"- [{r['severity']}] {KIND_LABEL.get(r.get('kind', 'violation'), '')}`{r['rule']}` {r['message']}" for r in enforced]
    if res["comparison"]["advisory"]:
        L += ["", "<details><summary>참고</summary>", ""] + [f"- {a}" for a in res["comparison"]["advisory"]] + ["", "</details>"]
    L += ["", version_line(res)]
    L += ["", f"_서버: {api_url} · 프로젝트 `{project}` · 예외 승인은 approver 가 서버에서 사유와 함께 한다(docs/operations.md)._"]
    return "\n".join(L)


def judge_line(jr: dict) -> str:
    """판정 모델 일치도 한 줄(#337). ARG 는 이 값으로 스스로 판단하지 않는다. 팀이 기준을 정했으면 기준과 동작을 같이 보인다."""
    if not jr.get("n"):
        return "_판정 모델 일치도: 메인·교차 판정이 둘 다 있는 호출이 없어 계산하지 않았다._"
    k = jr.get("kappa")
    s = f"_판정 모델 일치도(메인·교차, 재검토 전): 일치율 {jr['agreement']:.0%}, κ {'—' if k is None else f'{k:.2f}'} (n={jr['n']})"
    if jr.get("min_kappa") is not None:
        s += f" · 팀 기준 κ ≥ {jr['min_kappa']:g}, 표본 ≥ {jr.get('min_pairs', 0)} → {jr.get('status')}" + (f", 동작 `{jr['action']}`" if jr.get("action") else "")
    else:
        s += " · 팀 기준 없음(표시만)"
    if jr.get("n", 0) < 30:
        s += " · 표본이 작아 구간이 넓다"
    return s + "_"


def divergence_line(jd: dict, project: str, comparison_id: str) -> str:
    """갈린 케이스 수 한 줄(#337). 케이스별 상세는 서버 조회 API 에서 본다."""
    s = f"_판정 모델이 갈린 케이스: {jd['n_diverged']}건 (head, 메인·교차가 모두 채점한 호출 n={jd['n']}, 재검토 전)"
    if jd["small_sample"]:
        s += " · 표본이 작아 신뢰하기 어렵다"
    return s + f" · 모델별 결론: `GET /v1/projects/{project}/comparisons/{comparison_id}/judges`_"


def version_line(res: dict) -> str:
    """이 판정에 쓴 정책·평가 템플릿·데이터셋·판정 모델 버전 한 줄(#335). 같은 버전끼리만 비교·집계해야 한다."""
    p = res.get("policy") or {}
    parts = [f"정책 `{p.get('name', '?')}`" + (f" v{p['version']}" if p.get("version") else "") + (f" 지문 `{p['digest']}`" if p.get("digest") else "")]
    if p.get("checks"):
        parts.append("평가 템플릿 " + ", ".join(f"`{c['name']}@{c['digest'][:8]}`" for c in p["checks"]))
    v = (res.get("comparison") or {}).get("versions") or {}
    if v.get("dataset_digest"):
        parts.append(f"데이터셋 `{v['dataset_digest']}`")
    if v.get("judge_model"):
        parts.append(f"판정 모델 `{v['judge_model']}`")
    if v.get("judge_prompt_digest"):
        parts.append(f"판정 프롬프트 `{v['judge_prompt_digest'][:12]}`")
    return "_" + " · ".join(parts) + "_"
