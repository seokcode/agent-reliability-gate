"""#22 requester attribution, #24 per-API-key attribution, #48 project monthly budget checked before cluster runs."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from arg import prices
from arg.adapters.model_gateway import NullModelGateway
from arg.adapters.trace_store import NullTraceStore
from arg.api.app import create_app
from arg.api.auth import ChainAuthBackend, DbTokenBackend
from arg.api.settings import Settings
from arg.db.session import make_session_factory

from .conftest import _auth, hdr
from .test_api import make_dataset
from .test_usage_endpoint import post_result, tagged


@pytest.fixture(autouse=True)
def _prices(monkeypatch):
    monkeypatch.setenv("ARG_EVAL_CROSS_JUDGE", "solar-mini4")
    monkeypatch.setattr(prices, "_configured", {"solar-mini4": {"input_per_1m": 0.10, "output_per_1m": 0.40},
                                            "solar-pro4": {"input_per_1m": 0.15, "output_per_1m": 0.60}})


def _run(api, ds, who="alice", model="solar-mini4", judge=None, repeats=3):
    body = {"dataset_id": ds["id"], "ref": "head", "model": model, "prompt_id": "x", "repeats": repeats}
    if judge:
        body["judge"] = judge
    return api.post("/v1/projects/p1/runs", json=body, headers=hdr(who))


def test_no_budget_means_no_check(api, project):
    ds = make_dataset(api)
    r = _run(api, ds)
    assert r.status_code == 202 and not any("월 예산" in w for w in r.json()["warnings"])


def test_budget_set_by_admin_only_and_audited(api, project):
    assert api.put("/v1/projects/p1/budget", json={"monthly_budget_usd": 5, "reason": "pilot"}, headers=hdr("carol")).status_code == 403
    r = api.put("/v1/projects/p1/budget", json={"monthly_budget_usd": 5, "reason": "pilot"}, headers=hdr("admin"))
    assert r.status_code == 200 and r.json()["monthly_budget_usd"] == 5
    audit = api.get("/v1/projects/p1/audit", headers=hdr("carol")).json()
    assert any(a["action"] == "project.budget" and a["detail"]["new"] == 5 for a in audit)


def test_run_refused_when_estimate_exceeds_budget(api, project):
    ds = make_dataset(api)
    api.put("/v1/projects/p1/budget", json={"monthly_budget_usd": 0.000001, "reason": "tiny"}, headers=hdr("admin"))
    r = _run(api, ds)
    assert r.status_code == 422 and "월 예산" in r.json()["detail"]
    audit = api.get("/v1/projects/p1/audit", headers=hdr("carol")).json()
    assert any(a["action"] == "run.budget_refused" for a in audit)


def test_run_allowed_under_budget_with_warning(api, project):
    ds = make_dataset(api)
    pr = api.put("/v1/projects/p1/budget", json={"monthly_budget_usd": 100, "reason": "monthly cap"}, headers=hdr("admin"))
    assert pr.status_code == 200, pr.text
    r = _run(api, ds, judge="solar-pro4")
    assert r.status_code == 202, r.text
    assert any("월 예산 $100" in w for w in r.json()["warnings"]), r.json()["warnings"]


def test_unpriced_model_is_refused_while_budget_is_set(api, project):
    ds = make_dataset(api)
    api.put("/v1/projects/p1/budget", json={"monthly_budget_usd": 100, "reason": "monthly cap"}, headers=hdr("admin"))
    r = _run(api, ds, model="unknown-model")
    assert r.status_code == 422 and "추정할 수 없다" in r.json()["detail"]


def test_in_flight_runs_count_toward_the_month(api, project):
    ds = make_dataset(api)
    from arg import project_budget as pb
    one = pb.estimate_run(ds["n_cases"], 3, "solar-mini4", None, None)
    api.put("/v1/projects/p1/budget", json={"monthly_budget_usd": one * 1.5, "reason": "room for one"}, headers=hdr("admin"))
    assert _run(api, ds).status_code == 202          # first fits
    assert _run(api, ds).status_code == 422          # second would exceed: the first is still running
    b = api.get("/v1/projects/p1/budget", headers=hdr("bob")).json()
    assert b["spent_usd"] == pytest.approx(one, abs=1e-6)


def test_external_ci_runs_are_not_budget_checked(api, project):
    ds = make_dataset(api)
    api.put("/v1/projects/p1/budget", json={"monthly_budget_usd": 0.000001, "reason": "tiny"}, headers=hdr("admin"))
    r = api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "ref": "head", "model": "solar-mini4", "prompt_id": "x",
                                               "repeats": 3, "execute": False}, headers=hdr("alice"))
    assert r.status_code == 202


def test_usage_groups_by_requester(api, project):
    ds = make_dataset(api)
    post_result(api, ds, tagged("r-a", "platform", "triage", 0.25))
    rows = api.get("/v1/projects/p1/usage?group=requester", headers=hdr("bob")).json()["groups"]
    assert [g["key"] for g in rows] == [{"requester": "alice"}]


def test_run_records_the_api_key_and_usage_groups_by_key(engine, tmp_path, executor):
    sf = make_session_factory(engine)
    app = create_app(Settings(), sf, ChainAuthBackend([_auth(tmp_path), DbTokenBackend(sf)]), executor, NullModelGateway(), NullTraceStore())
    with TestClient(app) as c:
        assert c.post("/v1/projects", json={"slug": "p1", "name": "p"}, headers=hdr("admin")).status_code == 201
        c.post("/v1/projects/p1/members", json={"subject": "alice", "role": "evaluator"}, headers=hdr("admin"))
        key = c.post("/v1/keys", json={"name": "ci"}, headers=hdr("alice")).json()
        ds = make_dataset(c)
        r = c.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "ref": "head", "model": "solar-mini4", "prompt_id": "x", "repeats": 3},
                   headers=hdr(key["token"]))
        assert r.status_code == 202, r.text
        rid = r.json()["id"]
        doc = tagged(rid, "platform", "triage", 0.5)
        up = c.post(f"/v1/projects/p1/runs/{rid}/result", json={"status": "succeeded", "result": doc}, headers=hdr(key["token"]))
        assert up.status_code == 200, up.text
        rows = c.get("/v1/projects/p1/usage?group=api_key", headers=hdr("admin")).json()["groups"]
        assert [g["key"]["api_key"] for g in rows] == [key["id"]]


def test_default_cross_judge_without_price_is_refused(api, project, monkeypatch):
    """Review fix: with no chart value the Job cross-judges with gpt-6-luna; its cost must not be counted as 0."""
    monkeypatch.delenv("ARG_EVAL_CROSS_JUDGE")
    ds = make_dataset(api)
    api.put("/v1/projects/p1/budget", json={"monthly_budget_usd": 100, "reason": "monthly cap"}, headers=hdr("admin"))
    r = _run(api, ds, judge="solar-pro4")
    assert r.status_code == 422 and "추정할 수 없다" in r.json()["detail"]
    assert _run(api, ds).status_code == 202                 # no judge -> no cross judge -> estimable


def test_failed_cluster_runs_are_reported_as_unknown_cost(api, project, executor):
    ds = make_dataset(api)
    rid = _run(api, ds).json()["id"]
    api.post(f"/v1/projects/p1/runs/{rid}/result", json={"status": "failed", "error": "boom"}, headers=hdr("alice"))
    assert api.get("/v1/projects/p1/budget", headers=hdr("bob")).json()["unknown_cost_runs"] == 1
