"""#244: human-review priority uses evidence flags stored without response bodies."""
from arg import evidence, review
from arg.api import results

LOG = "Step 3\nnpm error code ERESOLVE\n##[error]Process completed with exit code 1."


def _cases(cid, pred, flags_per_rep):
    return [{"case_id": cid, "repeat_index": i + 1, "prediction": pred, "evidence_flags": f}
            for i, f in enumerate(flags_per_rep)]


def test_flags_detect_quote_missing_from_log():
    out = 'dependency_conflict\nEvidence: "this line is not in the log at all"'
    assert evidence.flags(out, LOG) == {"quote_not_in_log": True, "generic_evidence_only": False}


def test_flags_detect_generic_exit_line_only():
    out = 'dependency_conflict\nEvidence: "##[error]Process completed with exit code 1."'
    assert evidence.flags(out, LOG) == {"quote_not_in_log": False, "generic_evidence_only": True}


def test_flags_none_when_no_quote():
    assert evidence.flags("dependency_conflict", LOG) is None


def test_quote_not_in_log_raises_priority_by_its_weight():
    bad = {"quote_not_in_log": True, "generic_evidence_only": False}
    ok = {"quote_not_in_log": False, "generic_evidence_only": False}
    res = {"cases": _cases("a", "dependency_conflict", [bad, bad, ok]) + _cases("b", "dependency_conflict", [ok, ok, ok])}
    rows = {r["case_id"]: r for r in review.candidates(res, top=1.0)}
    assert round(rows["a"]["priority"] - rows["b"]["priority"], 4) == 0.10


def test_minority_flag_does_not_count():
    bad = {"quote_not_in_log": True, "generic_evidence_only": True}
    ok = {"quote_not_in_log": False, "generic_evidence_only": False}
    res = {"cases": _cases("a", "dependency_conflict", [bad, ok, ok]) + _cases("b", "dependency_conflict", [ok, ok, ok])}
    rows = {r["case_id"]: r for r in review.candidates(res, top=1.0)}
    assert rows["a"]["priority"] == rows["b"]["priority"]


def test_old_results_without_flags_keep_previous_scores():
    res = {"cases": _cases("a", "other", [None, None, None])}
    assert review.candidates(res, top=1.0)[0]["priority"] == -0.28


def test_slim_keeps_flags_but_not_body():
    doc = {"cases": [{"case_id": "a", "repeat_index": 1, "status": "passed", "prediction": "x", "output": "secret body",
                      "evidence_flags": {"quote_not_in_log": True, "generic_evidence_only": False}, "metrics": []}]}
    row = results.slim(doc)["cases"][0]
    assert row["evidence_flags"] == {"quote_not_in_log": True, "generic_evidence_only": False}
    assert "output" not in row
