"""GET /v1/projects/{slug}/usage — 저장된 결과 요약의 읽기 전용 집계(#130). DB 변경 없음, 응답 본문은 저장하지 않는다."""
from .conftest import hdr, load
from .test_api import make_dataset


def post_result(api, ds, doc, ref="head"):
    r = api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "ref": ref, "model": "solar-mini4", "prompt_id": "x", "repeats": 3},
                 headers=hdr("alice"))
    assert r.status_code == 202, r.text
    rid = r.json()["id"]
    up = api.post(f"/v1/projects/p1/runs/{rid}/result", json={"status": "succeeded", "result": doc, "artifact_uri": "file:///tmp/x.json"},
                  headers=hdr("alice"))
    assert up.status_code == 200, up.text
    return rid


def tagged(run_id, team, agent, total_cost, tokens=1000):
    d = load("head.json")
    d["run"]["run_id"] = run_id
    d["run"]["tags"] = {"team": team, "agent": agent}
    d["run"]["evaluator"].update({"judge_calls": 0, "judge_cost_usd": None, "judge_tokens": 0})     # 판정 호출 없음: 비용 합계에 판정이 섞이지 않게
    u = d["summary"]["usage"]
    u.update({"n_calls": 72, "total_tokens": tokens, "total_prompt_tokens": tokens - 100, "total_completion_tokens": 100, "total_cost": total_cost})
    return d


def test_usage_groups_by_team_and_agent_and_keeps_unknown_cost_unknown(api, project):
    ds = make_dataset(api)
    post_result(api, ds, tagged("r-a", "platform", "triage", 0.25, 1000))
    post_result(api, ds, tagged("r-b", "platform", "triage", 0.75, 2000))
    post_result(api, ds, tagged("r-c", "search", "ranker", None, 500))
    r = api.get("/v1/projects/p1/usage", headers=hdr("bob"))                       # viewer 도 읽을 수 있다
    assert r.status_code == 200, r.text
    body = r.json()
    rows = {(g["key"]["team"], g["key"]["agent"]): g for g in body["groups"]}
    plat, srch = rows[("platform", "triage")], rows[("search", "ranker")]
    assert plat["runs"] == 2 and plat["tokens"] == 3000 and plat["cost_usd"] == 1.0 and plat["cost_status"] == "measured"
    assert srch["cost_usd"] is None and srch["cost_status"] == "unknown"                 # 모름은 0 이 아니다
    assert body["runs_considered"] == 3 and body["skipped_runs"] == 0


def test_usage_group_param_since_and_validation(api, project):
    ds = make_dataset(api)
    post_result(api, ds, tagged("r-a", "platform", "triage", 0.25))
    post_result(api, ds, tagged("r-b", "search", "ranker", 0.5))
    by_team = api.get("/v1/projects/p1/usage?group=team", headers=hdr("bob")).json()
    assert {g["key"]["team"] for g in by_team["groups"]} == {"platform", "search"}
    assert api.get("/v1/projects/p1/usage?group=model", headers=hdr("bob")).json()["groups"][0]["key"] == {"model": "solar-mini4"}
    assert api.get("/v1/projects/p1/usage?since=2999-01-01", headers=hdr("bob")).json()["groups"] == []
    assert api.get("/v1/projects/p1/usage?group=colour", headers=hdr("bob")).status_code == 422
    assert api.get("/v1/projects/p1/usage?since=not-a-date", headers=hdr("bob")).status_code == 422


def test_usage_access_control_and_failed_runs_are_ignored(api, project):
    assert api.get("/v1/projects/p1/usage", headers=hdr("dave")).status_code == 403      # 프로젝트 멤버가 아니면 접근 불가
    assert api.get("/v1/projects/p1/usage").status_code == 401
    ds = make_dataset(api)
    r = api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "ref": "head", "model": "solar-mini4", "prompt_id": "x", "repeats": 3},
                 headers=hdr("alice"))
    api.post(f"/v1/projects/p1/runs/{r.json()['id']}/result", json={"status": "failed", "error": "boom"}, headers=hdr("alice"))
    assert api.get("/v1/projects/p1/usage", headers=hdr("bob")).json()["groups"] == []
