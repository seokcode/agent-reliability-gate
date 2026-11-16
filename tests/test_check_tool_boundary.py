"""#202: intentional check-tool failures are `other`; the convention must stay in the classify prompt and the boundary set stays valid."""
import json
import pathlib

from arg import common as ac, review, router

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "arg" / "prompts" / "templates" / "classify_p1.txt"
CASES = ROOT / "data" / "boundary" / "check_tool_failures.jsonl"
BEFORE = ROOT / "data" / "boundary" / "prompts" / "before_202.txt"


def test_classify_prompt_states_the_check_tool_convention_in_all_three_places():
    # Without these, solar-pro4 labelled 5/30 and solar-mini4 0/30 check-tool failures as `other` (docs/labels.md).
    t = TEMPLATE.read_text(encoding="utf-8")
    assert "including tools that fail on purpose to report findings" in t
    assert "A tool that fails ON PURPOSE to report findings is not a build, test or dependency failure" in t
    assert '"label": "other", "evidence": "2 files would be reformatted' in t


def test_before_override_differs_from_the_template_only_in_the_convention():
    # The "before" arm must change nothing but the three convention spots, or the measurement mixes in other variables.
    import difflib
    from arg import prompts
    base = prompts.resolve("classify-p1")
    before = prompts.resolve("classify-p1", prompts.read_override(BEFORE))
    assert before.digest == "0fbf40e0adb8d354" and sorted(before.changed) == ["boundaries", "categories", "examples"]
    removed = [l[1:] for l in difflib.unified_diff(base.text.splitlines(), before.text.splitlines(), lineterm="", n=0)
               if l.startswith("-") and not l.startswith("---")]
    added = [l[1:] for l in difflib.unified_diff(base.text.splitlines(), before.text.splitlines(), lineterm="", n=0)
             if l.startswith("+") and not l.startswith("+++")]
    assert added == ["- other: the cause IS visible but none of the categories above fits (cancellations, and failures of the CI platform itself)"]
    assert any("fails ON PURPOSE" in l for l in removed) and any("would be reformatted" in l for l in removed)
    assert all(("ON PURPOSE" in l or "fail on purpose" in l or l.startswith(("<", "{", "WARNING", "Run ruff", "Would reformat", "2 files", "##[error]")))
               for l in removed)


def test_boundary_set_uses_known_labels_and_has_controls():
    labels = set(json.loads((CASES.parent / "labels.json").read_text(encoding="utf-8")))
    rows = [json.loads(l) for l in CASES.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert all(r["expected_root_cause"] in labels for r in rows)
    checks = [r for r in rows if r["id"].startswith("check_")]
    controls = [r for r in rows if r["id"].startswith("ctrl_")]
    assert checks and all(r["expected_root_cause"] == "other" for r in checks)
    assert controls and all(r["expected_root_cause"] != "other" for r in controls)
    assert ac.cases_digest(CASES)                                     # loads as a dataset
    assert (CASES.parent / "labels.json").read_text(encoding="utf-8") == (ROOT / "data" / "ci" / "labels.json").read_text(encoding="utf-8")


def test_other_alone_is_not_escalated_but_other_with_repeat_disagreement_ranks_high():
    assert "other" not in router.HIGH_RISK
    assert not router.decide(has_label=True, category="other").escalate_to_human
    alone = router.human_priority(False, False, False, False, predicted_other=True)
    flipping = router.human_priority(True, False, False, False, predicted_other=True)
    nothing = router.human_priority(False, False, False, False, predicted_other=False)
    assert alone < nothing < flipping
    result = {"cases": [{"case_id": "a", "prediction": "other"}, {"case_id": "a", "prediction": "other"},
                        {"case_id": "b", "prediction": "other"}, {"case_id": "b", "prediction": "test_failure"}]}
    assert review.candidates(result, top=0.5)[0]["case_id"] == "b"
