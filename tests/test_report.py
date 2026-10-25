import json, pathlib
from arg import cli

FX = pathlib.Path(__file__).parent / "fixtures"


def test_compare_then_report_github_and_summary(tmp_path, capsys):
    cli.main(["compare", str(FX / "base.json"), str(FX / "head.json"), "--out-dir", str(tmp_path), "--name", "cmp"])
    res = json.loads((tmp_path / "cmp.json").read_text(encoding="utf-8"))
    assert res["comparison"]["report_mode"] == "report_only" and res["summary"]["worse"] >= 1
    capsys.readouterr()
    cli.main(["report", str(tmp_path / "cmp.json"), "--format", "github", "--out", str(tmp_path / "c.md")])
    md = (tmp_path / "c.md").read_text(encoding="utf-8")
    assert md.startswith("<!-- arg-report -->") and "| Correctness |" in md and "<details>" in md
    cli.main(["report", str(tmp_path / "cmp.json"), "--format", "summary", "--out", str(tmp_path / "s.md")])
    assert "<details>" not in (tmp_path / "s.md").read_text(encoding="utf-8")


def test_publish_writes_index(tmp_path):
    cli.main(["compare", str(FX / "base.json"), str(FX / "head.json"), "--out-dir", str(tmp_path), "--name", "cmp"])
    cli.main(["publish", str(tmp_path / "cmp.json"), "--to", str(tmp_path / "pub"), "--title", "t"])
    idx = json.loads((tmp_path / "pub" / "index.json").read_text(encoding="utf-8"))
    assert idx["comparisons"][0]["id"] == "cmp" and (tmp_path / "pub" / "cmp.json").exists()
