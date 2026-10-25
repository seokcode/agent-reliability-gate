import json, pathlib
from arg import cli, langfuse as lf

FX = pathlib.Path(__file__).parent / "fixtures"


def test_push_scores_uses_idempotent_ids_and_skips_missing_trace(monkeypatch, tmp_path, capsys):
    doc = json.loads((FX / "base.json").read_text(encoding="utf-8"))
    cases = doc["cases"][:2]
    cases[0]["trace_ref"] = {"trace_id": "t1", "url": None, "observed": True}
    cases[1]["trace_ref"] = None
    doc["cases"] = cases
    p = tmp_path / "run.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    sent = []
    monkeypatch.setattr(lf, "post_score", lambda t, n, v, comment=None, score_id=None: sent.append((t, n, v, score_id)))
    class A:  # argparse 대용
        run = str(p)
        metrics = "correctness"
    cli.cmd_push_scores(A)
    assert len(sent) == 1 and sent[0][0] == "t1" and sent[0][1] == "arg.correctness"
    assert sent[0][3] == f"{doc['run']['run_id']}:{cases[0]['case_id']}:r{cases[0]['repeat_index']}:correctness"
    assert "건너뜀 1" in capsys.readouterr().out
