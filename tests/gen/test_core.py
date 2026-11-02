"""생성형 평가 핵심: MT19937 표준값, 안전한 식, 명세 검증, 생성기 결정성·제약, 오라클 자동 검증, 합성, 가져오기."""
import json
import pytest

from arg.gen import build as gb, expr, generator, importer, oracle, spec as gs, synth
from arg.gen.mt19937 import MT19937, case_seed


# ----------------------------------------------------------------------------- MT19937
def test_mt19937_matches_cpp_std_values():
    assert MT19937(5489).u32() == 3499211612          # C++ std::mt19937 기본 시드의 첫 출력
    r = MT19937(5489)
    for _ in range(9999):
        r.u32()
    assert r.u32() == 4123659995                      # 표준이 명시한 10000번째 출력
    assert MT19937(1).u32() == 1791095845


def test_mt19937_helpers_are_deterministic_and_in_range():
    a, b = MT19937(42), MT19937(42)
    assert [a.randint(-5, 5) for _ in range(200)] == [b.randint(-5, 5) for _ in range(200)]
    r = MT19937(3)
    vals = [r.randint(10, 12) for _ in range(3000)]
    assert set(vals) == {10, 11, 12}
    assert all(0.0 <= r.random() < 1.0 for _ in range(500))
    big = MT19937(9).randint(0, 2 ** 70)               # 32비트를 넘는 범위
    assert 0 <= big <= 2 ** 70
    items = list(range(50)); r.shuffle(items)
    assert sorted(items) == list(range(50))


def test_case_seed_is_injective_for_small_indices():
    assert len({case_seed(123, i) for i in range(5000)}) == 5000


# ----------------------------------------------------------------------------- 식
def test_expr_evaluates_allowed_syntax():
    assert expr.evaluate("'big' if n > 3 and m < 2 else 'small'", {"n": 5, "m": 1}) == "big"
    assert expr.evaluate("max(a, b) + abs(-2)", {"a": 1, "b": 7}) == 9
    assert expr.evaluate("x in ['a', 'b']", {"x": "b"}) is True


@pytest.mark.parametrize("bad", ["__import__('os')", "a.b", "a[0]", "2 ** 9999", "lambda: 1", "[x for x in a]",
                                 "open('f')", "'a' * 99999999", "eval('1')", "print(1)"])
def test_expr_rejects_dangerous_syntax(bad):
    with pytest.raises(expr.ExprError):
        expr.evaluate(bad, {"a": [1], "x": 1})


# ----------------------------------------------------------------------------- 명세 / 생성기
def _spec(**over):
    d = {"version": 1, "name": "t", "seed": 5, "count": 30,
         "columns": [{"name": "n", "type": "int", "min": 1, "max": 100}, {"name": "m", "type": "int", "min": 1, "max": "n"}],
         "constraints": ["m <= n"], "oracle": {"kind": "expr", "expr": "'a' if n > 50 else 'b'"}}
    d.update(over)
    return d


def test_same_spec_same_cases_and_prefix_is_stable():
    s30, s10 = gs.load(_spec()), gs.load(_spec(count=10))
    a, b = generator.generate_inputs(s30), generator.generate_inputs(gs.load(_spec()))
    assert a == b
    assert generator.generate_inputs(s10) == a[:10]     # 개수를 줄여도 앞 케이스는 같다


def test_seed_changes_output():
    assert generator.generate_inputs(gs.load(_spec(seed=5))) != generator.generate_inputs(gs.load(_spec(seed=6)))


@pytest.mark.parametrize("ncols", [1, 2, 50])
def test_any_number_of_columns(ncols):
    cols = [{"name": f"c{i}", "type": ["int", "float", "bool", "choice", "str"][i % 5],
             **({"values": ["x", "y"]} if i % 5 == 3 else {})} for i in range(ncols)]
    s = gs.load(_spec(columns=cols, constraints=[], oracle=None, count=5))
    got = generator.generate_inputs(s)
    assert len(got) == 5 and all(len(g["input"]) == ncols for g in got)


def test_zero_columns_is_rejected():
    with pytest.raises(gs.SpecError):
        gs.load(_spec(columns=[]))


def test_constraints_and_dependent_ranges_hold():
    for g in generator.generate_inputs(gs.load(_spec(count=200, modes={"random": 1, "edge": 1}))):
        i = g["input"]
        assert 1 <= i["m"] <= i["n"] <= 100


def test_unsatisfiable_constraint_fails_loudly():
    s = gs.load(_spec(constraints=["n > 1000"], max_tries=20, count=3))
    with pytest.raises(gs.SpecError, match="제약"):
        generator.generate_inputs(s)


def test_unique_inputs():
    s = gs.load(_spec(columns=[{"name": "n", "type": "int", "min": 1, "max": 30}], constraints=[], count=30, unique=True))
    keys = [g["input"]["n"] for g in generator.generate_inputs(s)]
    assert sorted(keys) == list(range(1, 31))


@pytest.mark.parametrize("patch,msg", [
    ({"seed": -1}, "seed"), ({"count": 0}, "count"), ({"name": "bad name!"}, "name"),
    ({"version": 2}, "version"), ({"constraints": ["zz > 1"]}, "모르는 컬럼"),
    ({"columns": [{"name": "a", "type": "int", "max": "b"}]}, "정의되지 않은"),
    ({"columns": [{"name": "a", "type": "nope"}]}, "알 수 없다"),
    ({"columns": [{"name": "a", "type": "int"}, {"name": "a", "type": "int"}]}, "중복"),
    ({"render": "{zz}"}, "모르는 컬럼"), ({"constraints": ["__import__('os')"]}, "constraints"),
])
def test_spec_validation_errors(patch, msg):
    with pytest.raises(gs.SpecError, match=msg):
        gs.load(_spec(**patch))


# ----------------------------------------------------------------------------- 오라클 자동 검증 / build
def test_build_passes_with_alt_known_properties_and_labels():
    s = gs.load(_spec(oracle_alt={"kind": "expr", "expr": "'b' if n <= 50 else 'a'"}, labels=["a", "b"],
                      known=[{"input": {"n": 51, "m": 1}, "expected": "a"}], properties=["output in ['a', 'b']"]))
    res = gb.build(s)
    assert res["report"]["ok"] and res["report"]["checked"]["alt"] == 30


@pytest.mark.parametrize("patch,check", [
    ({"oracle_alt": {"kind": "expr", "expr": "'a'"}}, "alt"),
    ({"known": [{"input": {"n": 51, "m": 1}, "expected": "b"}]}, "known"),
    ({"properties": ["output == 'a'"]}, "property"),
    ({"labels": ["a"]}, "labels"),
])
def test_build_refuses_to_write_when_verification_fails(patch, check, tmp_path):
    res = gb.build(gs.load(_spec(**patch)))
    assert not res["report"]["ok"] and res["report"]["failures"][0]["check"] == check
    with pytest.raises(gs.SpecError):
        gb.write(res, tmp_path, "t")
    assert not list(tmp_path.glob("*.jsonl"))


def test_written_cases_match_runner_format(tmp_path):
    res = gb.build(gs.load(_spec()))
    p = gb.write(res, tmp_path, "t")
    rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()]
    assert all({"id", "category", "expected_root_cause", "evidence"} <= set(r) for r in rows)
    labels = json.loads((tmp_path / "labels.json").read_text(encoding="utf-8"))
    assert {r["expected_root_cause"] for r in rows} <= set(labels)
    from arg import common
    assert common.cases_digest(p)                       # 기존 데이터셋 지문 함수가 그대로 읽는다


def test_to_label_normalization():
    assert oracle.to_label(True) == "true" and oracle.to_label(3) == "3" and oracle.to_label({"b": 1, "a": 2}) == '{"a": 2, "b": 1}'


# ----------------------------------------------------------------------------- 정답 먼저 합성
def test_synth_is_deterministic_balanced_and_reader_agrees():
    r = synth.synthesize(11, 400)
    assert r["report"]["ok"], r["report"]["failures"][:2]
    assert r == synth.synthesize(11, 400)
    assert set(r["meta"]["label_distribution"].values()) == {50}
    assert set(r["meta"]["tiers"]) == {"easy", "mixed", "decoy"}


def test_decoy_tier_defeats_plain_keyword_matching():
    """경고 접두를 무시하고 키워드만 찾으면 미끼 때문에 여러 원인이 잡힌다(= 쉬운 방식으로는 못 푼다)."""
    r = synth.synthesize(2, 240)
    decoys = [c for c in r["cases"] if c["difficulty"] == "decoy"]
    naive = [{l for l, rx in synth._READER.items() if any(rx.search(x) for x in c["evidence"].splitlines())} for c in decoys]
    assert sum(1 for n in naive if len(n) > 1) >= len(decoys) * 0.9


def test_synth_rejects_bad_tiers():
    with pytest.raises(ValueError):
        synth.synthesize(1, 10, {"nope": 1})


# ----------------------------------------------------------------------------- 라벨 가져오기
def _jl(tmp_path, rows):
    p = tmp_path / "in.jsonl"
    p.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in rows), encoding="utf-8")
    return p


def test_import_accepts_labeled_rows_and_marks_source(tmp_path):
    p = _jl(tmp_path, [{"evidence": f"log {i}", "label": "x" if i % 2 else "y"} for i in range(30)])
    r = importer.import_jsonl(p, "mine")
    assert r["meta"]["count"] == 30 and r["labels"] == ["x", "y"] and r["cases"][0]["source"] == "imported"


@pytest.mark.parametrize("rows,msg", [
    ([{"evidence": "a"}], "라벨"), ([{"label": "x"}], "입력"), (["{bad json"], "JSON"),
    ([{"id": "1", "evidence": "a", "label": "x"}, {"id": "1", "evidence": "b", "label": "x"}], "중복"),
    ([[1, 2]], "객체"),
])
def test_import_rejects_bad_rows(tmp_path, rows, msg):
    with pytest.raises(gs.SpecError, match=msg):
        importer.import_jsonl(_jl(tmp_path, rows), "m")


def test_import_enforces_closed_label_set(tmp_path):
    with pytest.raises(gs.SpecError, match="닫힌 집합"):
        importer.import_jsonl(_jl(tmp_path, [{"evidence": "a", "label": "z"}]), "m", labels=["x"])


def test_import_warns_when_too_small(tmp_path):
    r = importer.import_jsonl(_jl(tmp_path, [{"evidence": "a", "label": "x"}]), "m")
    assert len(r["meta"]["warnings"]) == 2
