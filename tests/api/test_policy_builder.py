"""웹 콘솔 정책 작성 화면이 쓰는 목록(policy-catalog)과 검증(policy-check)."""
import pathlib

from arg import checks as chk
from arg import policy as pol
from arg.api import policy_catalog as cat

from .conftest import hdr

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_catalog_matches_check_template_files():
    for c in cat.CHECKS:
        loaded = chk.load(ROOT / c["file"])
        assert (loaded.name, loaded.metric, loaded.unit, loaded.direction) == (c["name"], c["metric"], c["unit"], c["direction"])


def test_every_starter_is_a_valid_policy():
    by = {c["name"]: c for c in cat.CHECKS}
    for s in cat.STARTERS:
        picked = [by[n] for n in s["checks"]]
        spec = {"version": 1, "name": s["id"], "mode": s["mode"], "on_warn": s["on_warn"],
                "rules": s["rules"] + [{"metric": c["metric"], c["threshold_key"]: c["default"], "required": True} for c in picked],
                "declared_metrics": {c["metric"]: {"unit": c["unit"], "direction": c["direction"], "check": c["name"]} for c in picked}}
        pol.load(spec)


def test_policy_check_validates_without_saving(api, project):
    got = api.get("/v1/projects/p1/policy-catalog", headers=hdr("bob"))
    assert got.status_code == 200 and {"metrics", "checks", "starters"} <= set(got.json())
    url = "/v1/projects/p1/policy-check"
    ok = api.post(url, json={"yaml": "version: 1\nname: t\nrules:\n  - metric: correctness\n    max_drop_pp: 3\n"}, headers=hdr("alice")).json()
    assert ok["ok"] and ok["spec"]["rules"][0]["metric"] == "correctness"
    typo = api.post(url, json={"yaml": "version: 1\nrules:\n  - metric: corectness\n    max_drop_pp: 3\n"}, headers=hdr("alice")).json()
    assert not typo["ok"] and "알 수 없다" in typo["error"]
    inherit = api.post(url, json={"yaml": "version: 1\ninherit: org-baseline\n"}, headers=hdr("alice")).json()
    assert not inherit["ok"] and "resolve" in inherit["error"]
    alias = api.post(url, json={"yaml": "a: &x [1]\nb: *x\n"}, headers=hdr("alice")).json()
    assert not alias["ok"] and "별칭" in alias["error"]
    date = api.post(url, json={"yaml": "version: 1\nwhen: 2026-01-01\n"}, headers=hdr("alice")).json()
    assert not date["ok"]
    assert api.post(url, json={}, headers=hdr("alice")).status_code == 422
    assert api.post(url, json={"spec": {}}, headers=hdr("bob")).status_code == 403       # viewer 는 불가
    assert api.get("/v1/projects/p1/policies", headers=hdr("alice")).json() == []        # 저장하지 않는다
