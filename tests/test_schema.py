import json, pathlib, pytest
from arg import adapter

FX = pathlib.Path(__file__).parent / "fixtures"


@pytest.mark.parametrize("name", ["base.json", "head.json", "full2b.json", "unpriced_head.json"])
def test_fixtures_valid_against_schema(name):
    adapter.validate(json.loads((FX / name).read_text(encoding="utf-8")))


def test_trace_ref_object_and_human_review_accepted():
    doc = json.loads((FX / "head.json").read_text(encoding="utf-8"))
    c = doc["cases"][0]
    c["trace_ref"] = {"trace_id": "a" * 32, "url": "http://x", "observed": True}
    c["human_review"] = {"status": "pending", "reason": "high-risk category"}
    c["prediction"] = "oom_killed"
    adapter.validate(doc)
