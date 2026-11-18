"""GET /v1/projects/{slug}/decisions (#15): 프로젝트 경계, 권한, 정렬, limit, 본문 비노출."""
from .conftest import hdr, load
from .test_api import make_dataset
from .test_run_lifecycle import submit


def make_comparison(api, token="alice", digest="34eb73a8222d0f9f", slug="p1"):
    ds = make_dataset(api, token=token, digest=digest, name=f"ci-{digest[:4]}")
    ids = []
    for doc in ("base.json", "head.json"):
        r = api.post(f"/v1/projects/{slug}/runs", json={"dataset_id": ds["id"], "model": "m", "prompt_id": "p", "ref": "head"}, headers=hdr(token))
        assert r.status_code == 202, r.text
        up = api.post(f"/v1/projects/{slug}/runs/{r.json()['id']}/result", json={"status": "succeeded", "result": load(doc)}, headers=hdr(token))
        assert up.status_code == 200, up.text
        ids.append(r.json()["id"])
    c = api.post(f"/v1/projects/{slug}/comparisons", json={"base_run_id": ids[0], "head_run_id": ids[1]}, headers=hdr(token))
    assert c.status_code == 201, c.text
    return c.json()["id"]


def make_policy(api, token="alice", slug="p1"):
    spec = {"version": 1, "name": "t", "approval": {}, "rules": [{"metric": "correctness", "max_drop_pp": 3.0}]}
    r = api.post(f"/v1/projects/{slug}/policies", json={"spec": spec}, headers=hdr(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def decide(api, cid, pid, slug="p1"):
    r = api.post(f"/v1/projects/{slug}/comparisons/{cid}/decision", json={"policy_id": pid}, headers=hdr("alice"))
    assert r.status_code == 201, r.text
    return r.json()


def test_empty_project_returns_empty_list_and_requires_membership(api, project):
    assert api.get("/v1/projects/p1/decisions", headers=hdr("bob")).json() == []              # viewer 가능
    assert api.get("/v1/projects/p1/decisions", headers=hdr("dave")).status_code == 403        # 비멤버
    assert api.get("/v1/projects/p1/decisions").status_code == 401                              # 무토큰


def test_lists_decisions_newest_first_with_effective_decision_and_no_comparison_body(api, project):
    cid = make_comparison(api)
    pid = make_policy(api)
    d1 = decide(api, cid, pid)
    d2 = decide(api, cid, pid)
    rows = api.get("/v1/projects/p1/decisions", headers=hdr("bob")).json()
    assert [r["id"] for r in rows] == [d2["id"], d1["id"]]                                      # 최신순
    assert {"id", "comparison_id", "decision", "effective_decision", "reasons", "overridden_by", "created_at"} <= set(rows[0])
    assert "result" not in rows[0] and "cases" not in str(rows[0])                              # 비교 결과 본문은 싣지 않는다
    assert rows[0]["decision"] == "fail" and rows[0]["effective_decision"] == "fail"  # 승인 전이어도 악화는 fail(방안 A, 2026-11-18)


def test_limit_is_applied_and_clamped(api, project):
    cid, pid = make_comparison(api), make_policy(api)
    for _ in range(3):
        decide(api, cid, pid)
    assert len(api.get("/v1/projects/p1/decisions?limit=2", headers=hdr("bob")).json()) == 2
    assert len(api.get("/v1/projects/p1/decisions?limit=0", headers=hdr("bob")).json()) == 1       # 하한 1
    assert len(api.get("/v1/projects/p1/decisions?limit=100000", headers=hdr("bob")).json()) == 3  # 상한 500 이내에서 전부


def test_other_projects_decisions_are_never_listed(api, project):
    cid, pid = make_comparison(api), make_policy(api)
    decide(api, cid, pid)
    assert api.post("/v1/projects", json={"slug": "p2", "name": "둘째"}, headers=hdr("admin")).status_code == 201
    assert api.post("/v1/projects/p2/members", json={"subject": "dave", "role": "viewer"}, headers=hdr("admin")).status_code == 201
    assert api.get("/v1/projects/p2/decisions", headers=hdr("dave")).json() == []               # p1 의 결정이 p2 에 새지 않는다
    assert len(api.get("/v1/projects/p1/decisions", headers=hdr("bob")).json()) == 1
