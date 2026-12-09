import json

from .conftest import hdr, load


def policy_spec(**over):
    s = {"version": 1, "name": "gate", "require_comparable": True,
         "rules": [{"metric": "correctness", "max_drop_pp": 3.0}, {"metric": "cost", "max_increase_pct": 50, "severity": "warn", "optional": True}]}
    s.update(over)
    return s


def make_dataset(api, token="alice", digest="34eb73a8222d0f9f", name="ci", version="1"):
    r = api.post("/v1/projects/p1/datasets", json={"name": name, "version": version, "digest": digest, "n_cases": 24}, headers=hdr(token))
    assert r.status_code == 201, r.text
    return r.json()


def run_with_result(api, ds, doc_name, ref):
    r = api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "ref": ref, "model": "solar-mini4", "prompt_id": "x", "repeats": 3}, headers=hdr("alice"))
    assert r.status_code == 202, r.text
    rid = r.json()["id"]
    up = api.post(f"/v1/projects/p1/runs/{rid}/result", json={"status": "succeeded", "result": load(doc_name), "artifact_uri": "file:///tmp/x.json"}, headers=hdr("alice"))
    assert up.status_code == 200, up.text
    return rid


def test_health_and_auth(api):
    from arg import adapter
    assert api.get("/healthz").json() == {"status": "ok", "result_schema": adapter.schema_digest()}
    assert api.get("/readyz").status_code == 200
    assert api.get("/v1/projects").status_code == 401                              # 토큰 없음
    assert api.get("/v1/projects", headers=hdr("nope")).status_code == 401         # 잘못된 토큰
    assert api.post("/v1/projects", json={"slug": "zz", "name": "z"}, headers=hdr("alice")).status_code == 403   # 플랫폼 관리자만 생성


def test_project_boundary_and_roles(api, project):
    assert api.get("/v1/projects/p1", headers=hdr("bob")).status_code == 200                      # viewer 조회 가능
    assert api.get("/v1/projects/p1", headers=hdr("dave")).status_code == 403                     # 멤버 아님
    assert api.get("/v1/projects/nonexistent", headers=hdr("dave")).status_code == 403            # 존재 여부를 흘리지 않는다
    assert api.get("/v1/projects/nonexistent", headers=hdr("admin")).status_code == 404
    assert api.post("/v1/projects/p1/datasets", json={"name": "a", "version": "1", "digest": "abcd", "n_cases": 1}, headers=hdr("bob")).status_code == 403   # viewer 는 쓰기 불가
    assert api.get("/v1/projects/p1/audit", headers=hdr("alice")).status_code == 403              # evaluator 는 감사 조회 불가
    # 다른 프로젝트의 자원은 보이지 않는다
    assert api.post("/v1/projects", json={"slug": "p2", "name": "프로젝트 2"}, headers=hdr("admin")).status_code == 201
    assert api.get("/v1/projects/p2/datasets", headers=hdr("alice")).status_code == 403
    assert [p["slug"] for p in api.get("/v1/projects", headers=hdr("alice")).json()] == ["p1"]
    assert {p["slug"] for p in api.get("/v1/projects", headers=hdr("admin")).json()} == {"p1", "p2"}


def test_dataset_and_policy_approval_need_approver(api, project):
    ds = make_dataset(api)
    assert api.post(f"/v1/projects/p1/datasets/{ds['id']}/approve", json={"evidence": "근거 링크"}, headers=hdr("alice")).status_code == 403
    r = api.post(f"/v1/projects/p1/datasets/{ds['id']}/approve", json={"evidence": "PR#12 검수 기록"}, headers=hdr("carol"))
    assert r.status_code == 200 and r.json()["approved"] and r.json()["approved_by"] == "carol"
    assert api.post(f"/v1/projects/p1/datasets/{ds['id']}/approve", json={"evidence": "x"}, headers=hdr("carol")).status_code == 422   # 근거는 비울 수 없다
    assert api.post("/v1/projects/p1/datasets", json={"name": "ci", "version": "1", "digest": "ffff", "n_cases": 1}, headers=hdr("alice")).status_code == 409   # 같은 버전 재등록 금지
    bad = api.post("/v1/projects/p1/policies", json={"spec": {"version": 1, "rules": [{"metric": "nope", "min_value": 1}]}}, headers=hdr("alice"))
    assert bad.status_code == 422 and "알 수 없다" in bad.json()["detail"]
    p = api.post("/v1/projects/p1/policies", json={"spec": policy_spec()}, headers=hdr("alice")).json()
    assert p["version"] == 1 and p["thresholds_approved"] is False
    assert api.post("/v1/projects/p1/policies", json={"spec": policy_spec()}, headers=hdr("alice")).json()["version"] == 2
    assert api.post(f"/v1/projects/p1/policies/{p['id']}/approve-thresholds", json={"evidence": "보정 기록"}, headers=hdr("alice")).status_code == 403


def test_run_lifecycle_cancel_and_executor_failure(api, project, executor):
    ds = make_dataset(api)
    r = api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "model": "m", "prompt_id": "p", "ref": "head"}, headers=hdr("alice"))
    run = r.json()
    assert r.status_code == 202 and run["status"] == "running" and run["job_name"].startswith("job-") and executor.submitted
    assert api.post(f"/v1/projects/p1/runs/{run['id']}/cancel", headers=hdr("alice")).json()["status"] == "cancelled"
    assert executor.cancelled == [run["job_name"]]
    assert api.post(f"/v1/projects/p1/runs/{run['id']}/cancel", headers=hdr("alice")).status_code == 409       # 이미 끝남
    executor.fail = True
    bad = api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "model": "m", "prompt_id": "p"}, headers=hdr("alice")).json()
    assert bad["status"] == "failed" and "실행기 오류" in bad["error"]                                          # 실행기 오류는 레코드에 남는다
    assert api.post("/v1/projects/p1/runs", json={"dataset_id": "not-a-uuid", "model": "m", "prompt_id": "p"}, headers=hdr("alice")).status_code == 422


def test_invalid_result_marks_run_failed(api, project):
    ds = make_dataset(api)
    rid = api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "model": "m", "prompt_id": "p"}, headers=hdr("alice")).json()["id"]
    r = api.post(f"/v1/projects/p1/runs/{rid}/result", json={"status": "succeeded", "result": {"run": {}, "cases": []}}, headers=hdr("alice"))
    assert r.status_code == 422
    run = api.get(f"/v1/projects/p1/runs/{rid}", headers=hdr("bob")).json()
    assert run["status"] == "failed" and "결과 형식 오류" in run["error"]


def test_results_never_store_response_text(api, project):
    ds = make_dataset(api)
    rid = run_with_result(api, ds, "head.json", "head")
    stored = api.get(f"/v1/projects/p1/runs/{rid}?include_result=true", headers=hdr("bob")).json()["result"]
    assert stored["cases"], "케이스 요약은 남아야 한다"
    blob = json.dumps(stored, ensure_ascii=False)
    assert all("output" not in c for c in stored["cases"]) and "Evidence:" not in blob
    assert all(set(c) <= {"case_id", "repeat_index", "status", "prediction", "trace_ref", "human_review", "metrics", "evidence_flags"} for c in stored["cases"])
    # evidence_flags 는 불리언 두 개뿐이다(#244): 본문이 섞일 자리가 없다
    assert all(c.get("evidence_flags") is None or set(c["evidence_flags"].values()) <= {True, False} for c in stored["cases"])


def test_comparison_and_release_decision_flow(api, project):
    ds = make_dataset(api)
    base = run_with_result(api, ds, "base.json", "base")
    head = run_with_result(api, ds, "head.json", "head")
    comp = api.post("/v1/projects/p1/comparisons", json={"base_run_id": base, "head_run_id": head}, headers=hdr("alice"))
    assert comp.status_code == 201 and comp.json()["result"]["comparison"]["comparability"]["comparable"]
    cid = comp.json()["id"]
    pol = api.post("/v1/projects/p1/policies", json={"spec": policy_spec()}, headers=hdr("alice")).json()
    # 1) 승인 전: 악화(-16.7%p)는 승인 전에도 fail 로 막힌다(방안 A). 승인 안 됨 사유도 함께 남는다
    d = api.post(f"/v1/projects/p1/comparisons/{cid}/decision", json={"policy_id": pol["id"]}, headers=hdr("alice")).json()
    assert d["decision"] == "fail" and d["exit_code"] == 1 and d["approved"] is False
    assert any(r["rule"].startswith("approval.") for r in d["reasons"])
    # 승인 부재가 함께 있는 결정은 override 할 수 없다(승인을 해야 한다)
    assert api.post(f"/v1/projects/p1/decisions/{d['id']}/override", json={"reason": "급해서 일단 통과시키려는 요청입니다"}, headers=hdr("carol")).status_code == 409
    # 개선 방향은 승인 전이면 not_ready(위반 없음 + 승인 없음)
    comp_up = api.post("/v1/projects/p1/comparisons", json={"base_run_id": head, "head_run_id": base}, headers=hdr("alice")).json()["id"]
    dn = api.post(f"/v1/projects/p1/comparisons/{comp_up}/decision", json={"policy_id": pol["id"]}, headers=hdr("alice")).json()
    assert dn["decision"] in ("not_ready",) and dn["exit_code"] == 1
    # 2) 데이터셋만 승인: 아직 승인 안 됨(threshold 미승인)이라 악화는 여전히 fail, 개선은 not_ready
    api.post(f"/v1/projects/p1/datasets/{ds['id']}/approve", json={"evidence": "검수 완료 PR#1"}, headers=hdr("carol"))
    d2 = api.post(f"/v1/projects/p1/comparisons/{cid}/decision", json={"policy_id": pol["id"]}, headers=hdr("alice")).json()
    assert d2["decision"] == "fail" and d2["approved"] is False
    # 3) threshold 승인 후: 정확도 악화(-16.7%p)가 fail 로 차단된다
    api.post(f"/v1/projects/p1/policies/{pol['id']}/approve-thresholds", json={"evidence": "보정 근거 문서"}, headers=hdr("carol"))
    d3 = api.post(f"/v1/projects/p1/comparisons/{cid}/decision", json={"policy_id": pol["id"]}, headers=hdr("alice")).json()
    assert d3["decision"] == "fail" and d3["exit_code"] == 1 and d3["approved"] is True and d3["effective_decision"] == "fail"
    # 4) evaluator 는 override 불가, approver 는 사유와 함께 가능(승인된 threshold 위반만)
    assert api.post(f"/v1/projects/p1/decisions/{d3['id']}/override", json={"reason": "충분히 긴 사유입니다"}, headers=hdr("alice")).status_code == 403
    assert api.post(f"/v1/projects/p1/decisions/{d3['id']}/override", json={"reason": "짧음"}, headers=hdr("carol")).status_code == 422
    o = api.post(f"/v1/projects/p1/decisions/{d3['id']}/override", json={"reason": "의도된 trade-off, PR#9에서 합의"}, headers=hdr("carol")).json()
    assert o["overridden_by"] == "carol" and o["effective_decision"] == "pass" and o["decision"] == "fail"   # 원래 결정은 보존된다
    # 5) 개선 방향(head→base)은 pass 또는 warn(비용 규칙)
    comp2 = api.post("/v1/projects/p1/comparisons", json={"base_run_id": head, "head_run_id": base}, headers=hdr("alice")).json()["id"]
    d4 = api.post(f"/v1/projects/p1/comparisons/{comp2}/decision", json={"policy_id": pol["id"]}, headers=hdr("alice")).json()
    assert d4["decision"] in ("pass", "warn") and d4["exit_code"] == 0
    assert len(api.get(f"/v1/projects/p1/comparisons/{cid}/decisions", headers=hdr("bob")).json()) == 3      # 위 흐름에서 cid 의 결정은 3개


def test_comparison_requires_succeeded_runs_in_same_project(api, project):
    ds = make_dataset(api)
    ok = run_with_result(api, ds, "base.json", "base")
    pending = api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "model": "m", "prompt_id": "p"}, headers=hdr("alice")).json()["id"]
    assert api.post("/v1/projects/p1/comparisons", json={"base_run_id": ok, "head_run_id": pending}, headers=hdr("alice")).status_code == 409
    api.post("/v1/projects", json={"slug": "p2", "name": "다른"}, headers=hdr("admin"))
    assert api.post("/v1/projects/p2/comparisons", json={"base_run_id": ok, "head_run_id": ok}, headers=hdr("admin")).status_code == 404   # 다른 프로젝트의 실행은 못 쓴다


def test_review_queue_ranks_and_records_review(api, project):
    ds = make_dataset(api)
    rid = run_with_result(api, ds, "head.json", "head")
    q = api.get(f"/v1/projects/p1/runs/{rid}/review-queue?top=0.5", headers=hdr("bob")).json()
    assert q["items"] and q["items"] == sorted(q["items"], key=lambda i: (-i["priority"], i["case_id"]))
    first = q["items"][0]["case_id"]
    assert api.post(f"/v1/projects/p1/runs/{rid}/review/{first}", json={"score": 0.5}, headers=hdr("bob")).status_code == 403     # viewer 불가
    assert api.post(f"/v1/projects/p1/runs/{rid}/review/{first}", json={"score": 1.5}, headers=hdr("alice")).status_code == 422   # 범위 밖
    assert api.post(f"/v1/projects/p1/runs/{rid}/review/nope_001", json={"score": 0.5}, headers=hdr("alice")).status_code == 404
    assert api.post(f"/v1/projects/p1/runs/{rid}/review/{first}", json={"score": 1.0, "note": "라벨 일치"}, headers=hdr("alice")).status_code == 200
    q2 = api.get(f"/v1/projects/p1/runs/{rid}/review-queue?top=0.5", headers=hdr("bob")).json()
    assert [i for i in q2["items"] if i["case_id"] == first][0]["reviewed"] is True


def test_every_write_is_audited(api, project):
    ds = make_dataset(api)
    api.post(f"/v1/projects/p1/datasets/{ds['id']}/approve", json={"evidence": "근거 링크 있음"}, headers=hdr("carol"))
    rid = run_with_result(api, ds, "base.json", "base")
    api.post(f"/v1/projects/p1/runs/{rid}/review/{load('base.json')['cases'][0]['case_id']}", json={"score": 1.0}, headers=hdr("alice"))
    log = api.get("/v1/projects/p1/audit?limit=200", headers=hdr("carol")).json()
    actions = [(a["actor"], a["action"]) for a in log]
    for want in [("root", "project.create"), ("root", "member.set"), ("alice", "dataset.create"), ("carol", "dataset.approve"),
                 ("alice", "run.submit"), ("alice", "run.result"), ("alice", "review.score")]:
        assert want in actions, f"감사 로그에 {want} 가 없다: {actions}"
    blob = json.dumps(log, ensure_ascii=False)
    assert "Bearer" not in blob and "alice-token" not in blob              # 토큰·비밀값은 감사 로그에 남지 않는다
