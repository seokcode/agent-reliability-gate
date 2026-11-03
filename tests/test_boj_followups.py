"""11/3 백준식 평가 실제 호출에서 드러난 결함의 회귀 시험(이슈 #141): 폴더 집계가 확장자 없는 결과를 놓침, 기준 정확도가 낮을 때 경고 없음."""
import copy
import json
import pathlib

from arg import compare as cp, usage as us
from arg.cli import main

ROOT = pathlib.Path(__file__).resolve().parents[1]
FX = ROOT / "ci" / "fixtures"


def _run_doc(run_id="r-a"):
    d = json.loads((FX / "head.json").read_text(encoding="utf-8"))
    d["run"]["run_id"] = run_id
    d["run"]["tags"] = {"team": "t1", "agent": "demo"}
    return d


# ---------------------------------------------------------------- arg usage 폴더 집계
def test_usage_directory_scan_reads_extensionless_result_files(tmp_path, capsys):
    """`arg run --out ID` 는 확장자 없는 결과 파일을 만든다. 폴더를 줘도 읽어야 한다."""
    (tmp_path / "run-one").write_text(json.dumps(_run_doc("r1")), encoding="utf-8")
    (tmp_path / "run-two.json").write_text(json.dumps(_run_doc("r2")), encoding="utf-8")
    (tmp_path / "run-one.raw.json").write_text(json.dumps({"config": {}, "calls": []}), encoding="utf-8")   # 원본은 집계 대상이 아니다
    (tmp_path / "notes.md").write_text("# 메모", encoding="utf-8")
    runs, _, _, skipped = us.load([str(tmp_path)])
    assert sorted(r["run_id"] for r in runs) == ["r1", "r2"]
    assert skipped == []                                       # .md 와 .raw.json 은 아예 후보가 아니다
    assert main(["usage", str(tmp_path), "--group", "team"]) == 0
    assert "| t1 |" in capsys.readouterr().out


def test_usage_says_so_when_nothing_could_be_read(tmp_path, capsys):
    (tmp_path / "junk").write_text("not json", encoding="utf-8")
    assert main(["usage", str(tmp_path)]) == 0
    err = capsys.readouterr().err
    assert "집계할 ARG 결과 파일이 없다" in err and "건너뜀 1개" in err           # 빈 표를 조용히 내지 않는다


# ---------------------------------------------------------------- 기준 정확도가 낮을 때의 경고
def _pair(base_corr, head_corr, stddev=0.0):
    b = json.loads((FX / "base.json").read_text(encoding="utf-8"))
    h = copy.deepcopy(b)
    for d, v in ((b, base_corr), (h, head_corr)):
        for m in d["summary"]["metrics"]:
            if m["name"] == "correctness":
                m["mean"], m["stddev"] = v, stddev
    return b, h


def _advisories(b, h):
    return cp.compare(b, h)["comparison"]["advisory"]


def test_low_base_accuracy_with_no_visible_change_warns_that_the_change_may_be_masked():
    adv = _advisories(*_pair(0.67, 0.67))
    assert any("기준(base) 정확도가 67%" in a and "가려져" in a for a in adv)


def test_no_masking_warning_when_base_is_accurate_or_a_real_change_was_seen():
    assert not any("가려져" in a for a in _advisories(*_pair(0.90, 0.90)))
    assert not any("가려져" in a for a in _advisories(*_pair(0.53, 0.35)))      # 낮아도 변화가 분명히 보이면 경고하지 않는다
