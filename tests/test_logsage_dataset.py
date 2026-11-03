"""LogSage 변환기(arg/datasets/logsage.py): 줄 범위 -> 근거 케이스, 넓은 범위 제외, 경로 탈출·깨진 라벨 건너뛰기, 가리기."""
import json

from arg.datasets import logsage as ls


def mk(root, repo, n, lines, rng):
    d = root / repo / f"pair_{n}" / "fail"
    d.mkdir(parents=True)
    (d / "content.txt").write_text("\n".join(lines), encoding="utf-8")
    (d / "label.json").write_text(json.dumps(rng) + "\n", encoding="utf-8")


def test_keeps_narrow_regions_and_maps_evidence_lines(tmp_path):
    lines = [f"2025-03-08T03:15:40.55Z step {i}" for i in range(1, 101)]
    lines[49] = "2025-03-08T03:15:40.55Z error: boom at a@b.com ghp_" + "a" * 30
    mk(tmp_path, "r1", 1, lines, {"start": 50, "end": 51})
    cases, st = ls.convert(tmp_path, context=10)
    assert st["kept"] == 1 and len(cases) == 1
    c = cases[0]
    assert c["id"] == "logsage-r1-pair_1" and c["license"].startswith("unspecified") and c["label_status"] == "human-region-only"
    assert "[EMAIL]" in c["log"] and "[TOKEN]" in c["log"] and "a@b.com" not in c["log"] and "2025-03-08T" not in c["log"]
    s, e = c["evidence_lines"]
    window = c["log"].splitlines()
    assert "error: boom" in window[s - 1] and e - s == 1                         # 줄 번호가 창 안에서 맞는다
    assert any("error: boom" in x for x in c["expected_evidence"])


def test_wide_and_broken_labels_are_skipped_and_counted(tmp_path):
    mk(tmp_path, "r1", 1, ["x"] * 200, {"start": 1, "end": 150})                # 넓은 범위
    mk(tmp_path, "r2", 1, ["x"] * 10, {"start": 5, "end": 99})                  # 범위가 로그 밖
    d = tmp_path / "r3" / "pair_1" / "fail"
    d.mkdir(parents=True)
    (d / "content.txt").write_text("x", encoding="utf-8")
    (d / "label.json").write_text("not json", encoding="utf-8")
    cases, st = ls.convert(tmp_path)
    assert cases == [] and st == {"pairs": 3, "kept": 0, "skipped_wide": 1, "skipped_unreadable": 2}
    assert ls.convert(tmp_path, max_span=500)[1]["kept"] == 1                    # 기준을 넓히면 포함


def test_window_is_capped(tmp_path):
    mk(tmp_path, "r1", 1, ["l"] * 1000, {"start": 900, "end": 905})
    c = ls.convert(tmp_path, context=500, max_lines=50)[0][0]
    assert len(c["log"].splitlines()) == 50 and 1 <= c["evidence_lines"][0] <= 50


def test_cli_writes_jsonl(tmp_path):
    mk(tmp_path, "r1", 1, ["a", "b", "c", "d"], {"start": 2, "end": 3})
    out = tmp_path / "o" / "c.jsonl"
    assert ls.main(["--root", str(tmp_path), "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8").splitlines()[0])["id"] == "logsage-r1-pair_1"
