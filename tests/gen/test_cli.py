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


# ---- 케이스 수 기준 초과: 막지 않고 경고 + 재확인 (#160). 기준을 작게 낮춰 실제로 큰 생성을 하지 않는다.
def _small_limit(monkeypatch, n=10):
    from arg.gen import spec as gs
    monkeypatch.setattr(gs, "WARN_COUNT", n)


def _fake_stdin(monkeypatch, tty, answer=None):
    import sys

    class In:
        def isatty(self):
            return tty
    monkeypatch.setattr(sys, "stdin", In())
    monkeypatch.setattr("builtins.input", lambda prompt="": answer)


def test_over_limit_non_interactive_stops_without_yes_and_runs_with_yes(tmp_path, monkeypatch, capsys):
    _small_limit(monkeypatch)
    _fake_stdin(monkeypatch, tty=False)
    sp = tmp_path / "demo.yaml"; sp.write_text(SPEC, encoding="utf-8")       # count 15 > 10
    out = tmp_path / "o"
    assert cli.main(["gen", "build", str(sp), "--out-dir", str(out)]) == 2
    err = capsys.readouterr().err
    assert "경고" in err and "15건" in err and "--yes" in err and not out.exists()
    assert cli.main(["gen", "build", str(sp), "--out-dir", str(out), "--yes"]) == 0 and (out / "demo.jsonl").exists()


def test_over_limit_interactive_asks_and_respects_the_answer(tmp_path, monkeypatch):
    _small_limit(monkeypatch)
    sp = tmp_path / "demo.yaml"; sp.write_text(SPEC, encoding="utf-8")
    _fake_stdin(monkeypatch, tty=True, answer="n")
    assert cli.main(["gen", "build", str(sp), "--out-dir", str(tmp_path / "no")]) == 2 and not (tmp_path / "no").exists()
    _fake_stdin(monkeypatch, tty=True, answer="")                              # 기본값은 N
    assert cli.main(["gen", "build", str(sp), "--out-dir", str(tmp_path / "empty")]) == 2
    _fake_stdin(monkeypatch, tty=True, answer="y")
    assert cli.main(["gen", "build", str(sp), "--out-dir", str(tmp_path / "yes")]) == 0


def test_exactly_at_limit_needs_no_confirmation_and_synth_verify_follow_the_same_rule(tmp_path, monkeypatch):
    _small_limit(monkeypatch, 15)
    _fake_stdin(monkeypatch, tty=False)
    sp = tmp_path / "demo.yaml"; sp.write_text(SPEC, encoding="utf-8")
    assert cli.main(["gen", "build", str(sp), "--out-dir", str(tmp_path / "o")]) == 0          # 15 == 기준: 초과가 아니다
    _small_limit(monkeypatch, 10)
    assert cli.main(["gen", "verify", str(sp), "--cases", str(tmp_path / "o" / "demo.jsonl")]) == 2
    assert cli.main(["gen", "verify", str(sp), "--cases", str(tmp_path / "o" / "demo.jsonl"), "--yes"]) == 0
    assert cli.main(["gen", "synth", "--seed", "3", "--count", "24", "--out-dir", str(tmp_path / "s")]) == 2
    assert cli.main(["gen", "synth", "--seed", "3", "--count", "24", "--out-dir", str(tmp_path / "s"), "--yes"]) == 0


def test_count_has_no_upper_bound_but_still_must_be_a_positive_integer(tmp_path):
    from arg.gen import spec as gs
    d = {"version": 1, "name": "t", "seed": 1, "count": 5_000_000, "columns": [{"name": "n", "type": "int", "min": 1, "max": 9}],
         "oracle": {"kind": "expr", "expr": "n"}}
    assert gs.load(d).count == 5_000_000                                       # 상한 오류 없음
    for bad in (0, -1, True, "5", 2.5):
        try:
            gs.load({**d, "count": bad})
        except gs.SpecError:
            continue
        raise AssertionError(f"count={bad!r} 를 받아들였다")
