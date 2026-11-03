"""마크다운 표 셀 이스케이프(#158): 셀 값의 | 와 줄바꿈이 열 개수를 바꾸지 않는다."""
import json
import pathlib

from arg import compare as cp, matrix as mx, usage
from arg.mdutil import md_cell

BS = chr(92)
FX = pathlib.Path(__file__).parent / "fixtures"


def ncols(line: str) -> int:
    """GFM 규칙: 역슬래시로 이스케이프된 | 는 구분자가 아니다. 한 줄의 셀 개수."""
    body = line.strip()
    body = body[1:-1] if body.startswith("|") and body.endswith("|") else body
    n, esc = 1, False
    for ch in body:
        if esc:
            esc = False
        elif ch == BS:
            esc = True
        elif ch == "|":
            n += 1
    return n


def table_lines(md: str) -> list[str]:
    return [x for x in md.splitlines() if x.startswith("|")]


def test_md_cell_escapes_pipes_newlines_and_backslashes():
    assert md_cell("a|b") == "a" + BS + "|b"
    assert md_cell("a\nb\tc  d") == "a b c d"
    assert md_cell(None) == "" and md_cell(3) == "3"
    assert md_cell("x" + BS + "|y") == "x" + BS * 3 + "|y"        # 값에 있던 역슬래시가 | 이스케이프를 무력화하지 못한다


def test_ncols_helper_itself():
    assert ncols("| a | b" + BS + "|c | d |") == 3


def test_usage_table_keeps_column_count_with_hostile_keys():
    rows = [{"key": {"model": "m|x", "prompt": "p\nq"}, "runs": 1, "calls": 2, "tokens": 3, "cost_usd": 0.1, "cost_status": "measured"}]
    t = table_lines(usage.table(rows, ["model", "prompt"]))
    assert len(t) == 3 and {ncols(x) for x in t} == {6}
    assert "m" + BS + "|x" in t[2] and "p q" in t[2]


def test_matrix_table_keeps_column_count_with_hostile_names():
    row = {"run_id": "r|1", "model": "m|odel", "prompt": "p\n|rompt", "correctness": 0.5, "correctness_std": None, "format_compliance": 1.0,
           "tokens": 10.0, "cost": None, "attack_resistance": None, "repeats": 1, "is_baseline": True, "comparable": True, "delta": None}
    md = mx.markdown({"baseline": "r|1", "rows": [row], "notes": []})
    t = table_lines(md)
    assert {ncols(x) for x in t} == {9} and "r" + BS + "|1" in t[2]


def test_compare_changed_cases_table_keeps_column_count_with_hostile_case_id():
    b, h = (json.loads((FX / n).read_text(encoding="utf-8")) for n in ("base.json", "head.json"))
    res = cp.compare(b, h)
    for d in res["cases_diff"]:
        d["case_id"] = "case|" + d["case_id"]
        d["base_label"], d["head_label"] = "a|b", "c\nd"
    md = cp.markdown(b, h, res["comparison"], res["cases_diff"])
    cases = [x for x in table_lines(md) if "case" + BS + "|" in x]
    assert cases and {ncols(x) for x in cases} == {5}
