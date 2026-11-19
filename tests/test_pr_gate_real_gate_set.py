"""CI 게이트용 실데이터 세트(data/ci/real/gate/): CI 프롬프트의 라벨 공간과 맞는지, 실데이터 후보에서 온 것인지, 한계가 문서에 적혀 있는지."""
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
GATE = ROOT / "data" / "ci" / "real" / "gate"
REAL = ROOT / "data" / "ci" / "real"


def rows(p):
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def prompt_labels():
    t = (ROOT / "data" / "ci" / "prompts" / "ci_full.txt").read_text(encoding="utf-8")
    return set(re.findall(r"^- (\w+):", t, re.M))


def test_every_gate_case_has_a_label_the_ci_prompt_can_answer():
    labels = prompt_labels()
    assert len(labels) == 8
    gate = rows(GATE / "cases.jsonl")
    assert gate and all(r["expected_root_cause"] in labels for r in gate)
    allowed = set(json.loads((GATE / "labels.json").read_text(encoding="utf-8")))
    assert labels <= allowed and all(r["expected_root_cause"] in allowed for r in gate)


def test_gate_set_is_a_relabelled_subset_of_the_real_candidate_and_excludes_other():
    real = {r["id"]: r for r in rows(REAL / "pr_gate_real_cases.jsonl")}
    gate = rows(GATE / "cases.jsonl")
    assert {r["id"] for r in gate} <= set(real) and len(gate) == 50
    assert all(r["expected_root_cause"] != "other" for r in gate)
    for r in gate:
        src = real[r["id"]]["expected_root_cause"]
        assert r["expected_root_cause"] == ("network_timeout" if src == "network_error" else src)
        assert r["license"] == "CC BY 4.0" and r["status"] == "provisional" and r["evidence"] == real[r["id"]]["evidence"]


def test_label_coverage_is_documented_and_matches_the_data():
    gate = rows(GATE / "cases.jsonl")
    from collections import Counter
    c = Counter(r["expected_root_cause"] for r in gate)
    assert c == {"test_failure": 34, "compile_error": 12, "network_timeout": 3, "missing_secret_or_config": 1}
    doc = (REAL / "SOURCES.md").read_text(encoding="utf-8")
    assert "게이트 세트" in doc and "50건" in doc and "0건" in doc          # 라벨 5종이 실제 로그 0건이라는 한계가 적혀 있어야 한다
