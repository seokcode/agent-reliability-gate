"""arg gen CLI: build / verify / synth / import 의 종료 코드와 산출물."""
import json

from arg import cli

SPEC = """version: 1
name: demo
seed: 7
count: 15
columns:
  - {name: n, type: int, min: 1, max: 1000}
  - {name: kind, type: choice, values: [a, b]}
oracle: {kind: expr, expr: "'big' if n > 500 else 'small'"}
"""


def test_build_then_verify_then_detect_tampering(tmp_path, capsys):
    sp = tmp_path / "demo.yaml"; sp.write_text(SPEC, encoding="utf-8")
    out = tmp_path / "o"
    assert cli.main(["gen", "build", str(sp), "--out-dir", str(out)]) == 0
    assert (out / "demo.jsonl").exists() and (out / "labels.json").exists() and (out / "demo.meta.json").exists()
    assert cli.main(["gen", "verify", str(sp), "--cases", str(out / "demo.jsonl")]) == 0
    rows = (out / "demo.jsonl").read_text(encoding="utf-8").splitlines()
    (out / "demo.jsonl").write_text("\n".join(rows[:-1]) + "\n", encoding="utf-8")
    assert cli.main(["gen", "verify", str(sp), "--cases", str(out / "demo.jsonl")]) == 1


def test_build_failures_exit_2_and_write_nothing(tmp_path, capsys):
    sp = tmp_path / "bad.yaml"; sp.write_text(SPEC.replace("count: 15", "count: 0"), encoding="utf-8")
    assert cli.main(["gen", "build", str(sp), "--out-dir", str(tmp_path / "o")]) == 2
    assert not (tmp_path / "o").exists()
    py = tmp_path / "py.yaml"
    py.write_text(SPEC.replace("oracle: {kind: expr, expr: \"'big' if n > 500 else 'small'\"}", "oracle: {kind: python, path: nope.py}"), encoding="utf-8")
    assert cli.main(["gen", "build", str(py), "--out-dir", str(tmp_path / "o2")]) == 2     # --allow-exec 없이는 거부


def test_synth_and_import(tmp_path):
    out = tmp_path / "s"
    assert cli.main(["gen", "synth", "--seed", "3", "--count", "24", "--out-dir", str(out), "--name", "s"]) == 0
    meta = json.loads((out / "s.meta.json").read_text(encoding="utf-8"))
    assert meta["verification"]["ok"] and meta["count"] == 24
    src = tmp_path / "in.jsonl"
    src.write_text("\n".join(json.dumps({"evidence": f"l{i}", "label": "x"}) for i in range(3)), encoding="utf-8")
    assert cli.main(["gen", "import", str(src), "--name", "imp", "--out-dir", str(tmp_path / "i")]) == 0
    assert cli.main(["gen", "synth", "--seed", "1", "--tiers", "bogus", "--out-dir", str(tmp_path / "x")]) == 2
