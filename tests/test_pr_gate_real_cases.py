"""실데이터 PR 게이트 후보(data/ci/real/): 형식·라이선스 표기·비밀값 가림·재현. 모델 호출 없음."""
import json
import pathlib
import re

from arg.github_app.logs import mask

ROOT = pathlib.Path(__file__).resolve().parents[1]
REAL = ROOT / "data" / "ci" / "real"


def rows():
    return [json.loads(x) for x in (REAL / "pr_gate_real_cases.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]


def test_cases_have_required_fields_unique_ids_and_known_labels():
    rs = rows()
    labels = set(json.loads((REAL / "labels.json").read_text(encoding="utf-8")))
    assert len(rs) == 83 and len({r["id"] for r in rs}) == 83
    for r in rs:
        assert {"id", "category", "expected_root_cause", "evidence"} <= set(r) and r["evidence"].strip()
        assert r["expected_root_cause"] in labels and r["category"] == r["expected_root_cause"]
        assert r["license"] == "CC BY 4.0" and r["source"] == "logchunks" and r["status"] == "provisional"
    from arg import labels as L
    assert labels <= set(L.ALL)


def test_attribution_and_provisional_notice_are_in_sources():
    t = (REAL / "SOURCES.md").read_text(encoding="utf-8")
    assert "CC BY 4.0" in t and "10.5281/zenodo.3632351" in t and "잠정" in t and "사람" in t


def test_no_emails_or_secret_like_strings_remain():
    for r in rows():
        ev = r["evidence"]
        assert not re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", ev), r["id"]
        assert mask(ev) == ev, r["id"]


def test_builder_maps_legacy_label_filters_confidence_and_masks():
    import importlib.util
    spec = importlib.util.spec_from_file_location("b", ROOT / "scripts" / "build_pr_gate_real_cases.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    src = [{"source_id": "a#1", "label": "network_timeout", "confidence": "high", "evidence": "timeout contact me a@b.com", "repo": "o@r"},
           {"source_id": "a#2", "label": "other", "confidence": "low", "evidence": "x"},
           {"source_id": "a#1", "label": "network_timeout", "confidence": "high", "evidence": "dup"}]
    out = m.build(src)
    assert len(out) == 1 and out[0]["expected_root_cause"] == "network_error" and "[EMAIL]" in out[0]["evidence"] and "a@b.com" not in out[0]["evidence"]
