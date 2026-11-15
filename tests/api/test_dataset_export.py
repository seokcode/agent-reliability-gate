"""A dataset stored as ARG items (no external source_uri) can be evaluated by a cluster Job: the Job reads it back
as JSONL from the API, and the content digest must be the same as the original file's (otherwise the Job refuses it)."""
import json
import pathlib

from arg import common as ac

from .conftest import hdr

ROOT = pathlib.Path(__file__).resolve().parents[2]
CASES = ROOT / "data" / "ci" / "ci_failure_cases.jsonl"


def _upload_items(api, ds_id):
    for i, line in enumerate(l for l in CASES.read_text(encoding="utf-8").splitlines() if l.strip()):
        row = json.loads(line)
        body = {"item_key": row["id"], "input": {"evidence": row["evidence"], "category": row["category"]},
                "expected_output": {"expected_root_cause": row["expected_root_cause"]}, "meta": {"position": i}}
        r = api.put(f"/v1/projects/p1/datasets/{ds_id}/items/{row['id']}", json=body, headers=hdr("alice"))
        assert r.status_code == 200, r.text


def test_export_reproduces_the_original_file_digest(api, project, tmp_path):
    digest = ac.cases_digest(CASES)
    ds = api.post("/v1/projects/p1/datasets", json={"name": "ci", "version": "1", "digest": digest, "n_cases": 24}, headers=hdr("alice")).json()
    _upload_items(api, ds["id"])
    r = api.get(f"/v1/projects/p1/datasets/{ds['id']}/export.jsonl", headers=hdr("bob"))     # viewer can read, like /items
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/x-ndjson")
    out = tmp_path / "x.jsonl"
    out.write_bytes(r.content)
    assert ac.cases_digest(out) == digest


def test_export_of_a_dataset_without_items_is_404(api, project):
    ds = api.post("/v1/projects/p1/datasets", json={"name": "e", "version": "1", "digest": "abcd1234", "n_cases": 1}, headers=hdr("alice")).json()
    assert api.get(f"/v1/projects/p1/datasets/{ds['id']}/export.jsonl", headers=hdr("bob")).status_code == 404


def test_non_member_cannot_export(api, project):
    ds = api.post("/v1/projects/p1/datasets", json={"name": "e", "version": "1", "digest": "abcd1234", "n_cases": 1}, headers=hdr("alice")).json()
    assert api.get(f"/v1/projects/p1/datasets/{ds['id']}/export.jsonl", headers=hdr("dave")).status_code in (403, 404)


def test_cluster_run_without_source_uri_points_the_job_at_the_export(api, project, executor):
    ds = api.post("/v1/projects/p1/datasets", json={"name": "ci", "version": "1", "digest": ac.cases_digest(CASES), "n_cases": 24},
                  headers=hdr("alice")).json()
    api.post("/v1/projects/p1/runs", json={"dataset_id": ds["id"], "model": "m", "prompt_id": "p"}, headers=hdr("alice"))
    req = executor.submitted[0]
    assert req.dataset_source_uri is None and req.dataset_id == ds["id"]


def test_item_input_cannot_override_the_case_id(api, project):
    ds = api.post("/v1/projects/p1/datasets", json={"name": "e", "version": "1", "digest": "abcd1234", "n_cases": 1}, headers=hdr("alice")).json()
    body = {"item_key": "k1", "input": {"id": "spoofed", "evidence": "x", "category": "test_failure"}, "expected_output": {"expected_root_cause": "test_failure"}}
    assert api.put(f"/v1/projects/p1/datasets/{ds['id']}/items/k1", json=body, headers=hdr("alice")).status_code == 200
    row = json.loads(api.get(f"/v1/projects/p1/datasets/{ds['id']}/export.jsonl", headers=hdr("bob")).text.strip())
    assert row["id"] == "k1"
