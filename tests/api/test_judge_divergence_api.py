"""GET /v1/projects/{slug}/comparisons/{comparison_id}/judges (#337): per-model conclusions, diverged cases, final decision, access."""
from .conftest import hdr, load
from .test_api import make_dataset
from .test_project_decisions import decide, make_policy


def make_comparison(api):
    ds = make_dataset(api)
    head = load("head.json")
    head["run"]["evaluator"].update({"judge_cross_model": "cross-j", "judge_cross_agreement": {
        "n": 2, "agreement": 0.5, "kappa": 0.0, "main_pass_rate": 1.0, "cross_pass_rate": 0.5}})
    head["cases"][0]["judge_verdicts"] = {"main": True, "cross": False}
    head["cases"][1]["judge_verdicts"] = {"main": True, "cross": True}
    ids = []
    for ref, doc in (("base", load("base.json")), ("head", head)):
        r = api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "model": "m", "prompt_id": "p", "ref": ref}, headers=hdr("alice"))
        assert r.status_code == 202, r.text
        up = api.post(f"/v1/projects/p1/runs/{r.json()['id']}/result", json={"status": "succeeded", "result": doc}, headers=hdr("alice"))
        assert up.status_code == 200, up.text
        ids.append(r.json()["id"])
    c = api.post("/v1/projects/p1/comparisons", json={"base_run_id": ids[0], "head_run_id": ids[1]}, headers=hdr("alice"))
    assert c.status_code == 201, c.text
    return c.json()["id"], ids[1], head["cases"][0]["case_id"]


def url(cid, slug="p1"):
    return f"/v1/projects/{slug}/comparisons/{cid}/judges"


def test_viewer_reads_model_conclusions_diverged_cases_and_final_decision(api, project):
    cid, head_run, case_id = make_comparison(api)
    r = api.get(url(cid), headers=hdr("bob"))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["comparison_id"] == cid and d["head_run_id"] == head_run
    assert [(m["role"], m["model"]) for m in d["models"]] == [("main", "solar-pro4"), ("cross", "cross-j")]
    assert d["n"] == 2 and d["kappa"] == 0.0 and d["small_sample"] is True and d["n_diverged"] == 1
    assert d["cases"] == [{"case_id": case_id, "conclusion": "unresolved",
                           "verdicts": [{"repeat_index": 1, "main": "pass", "cross": "fail", "recheck": None}]}]
    assert d["decision"] is None                                       # no release decision yet

    pid = make_policy(api)
    decide(api, cid, pid)
    latest = decide(api, cid, pid)
    got = api.get(url(cid), headers=hdr("bob")).json()["decision"]
    assert got["id"] == latest["id"] and got["decision"] == latest["decision"] and got["effective_decision"] == latest["effective_decision"]


def test_human_review_is_reflected_in_the_case_conclusion(api, project):
    cid, head_run, case_id = make_comparison(api)
    r = api.post(f"/v1/projects/p1/runs/{head_run}/review/{case_id}", json={"score": 1.0, "note": "사람이 확인"}, headers=hdr("alice"))
    assert r.status_code == 200, r.text
    assert api.get(url(cid), headers=hdr("bob")).json()["cases"][0]["conclusion"] == "human_reviewed"


def test_access_control_matches_other_comparison_routes(api, project):
    cid, _, _ = make_comparison(api)
    assert api.get(url(cid)).status_code == 401                                        # no token
    assert api.get(url(cid), headers=hdr("dave")).status_code == 403                   # not a member
    assert api.post("/v1/projects", json={"slug": "p2", "name": "둘째"}, headers=hdr("admin")).status_code == 201
    assert api.post("/v1/projects/p2/members", json={"subject": "dave", "role": "viewer"}, headers=hdr("admin")).status_code == 201
    assert api.get(url(cid, "p2"), headers=hdr("dave")).status_code == 404             # another project's comparison
    assert api.get(url("not-a-uuid"), headers=hdr("bob")).status_code == 422
