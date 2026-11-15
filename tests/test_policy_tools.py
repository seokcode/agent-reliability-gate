"""정책 도구(arg/policy_tools.py, arg policy ...) 테스트. 모델 호출 없음."""
import json
import pathlib

import pytest
import yaml

from arg import cli, policy as pol
from arg import policy_tools as pt

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT = ROOT / "policies" / "default.yaml"
CATS = ["a", "b", "c", "d"]


def mk(name, n_wrong, n=120):
    """base 는 전부 정답, head 는 앞에서 n_wrong 건이 오답인 비교 결과(케이스별 정오 포함)."""
    cd, bs, hs, per = [], [], [], {}
    for i in range(n):
        cat = CATS[i % 4]
        h = 0.0 if i < n_wrong else 1.0
        cd.append({"case_id": f"case{i:03d}", "category": cat, "base_correct_rate": 1.0, "head_correct_rate": h})
        per.setdefault(cat, []).append(h - 1.0)
    chg = 100.0 * (n - n_wrong) / n - 100.0
    macro = 100.0 * sum(sum(v) / len(v) for v in per.values()) / len(per)
    return {"base": {"run_id": "base"}, "head": {"run_id": name, "dataset": {"digest": "D1"}},
            "comparison": {"comparability": {"comparable": True, "reasons": []},
                           "delta": [{"name": "correctness", "base": 1.0, "head": 1 + chg / 100, "change": chg, "within_noise": False},
                                     {"name": "correctness_macro", "base": 1.0, "head": 1.0, "change": macro, "within_noise": False}]},
            "cases_diff": cd}


def suite():
    return {n: mk(n, w) for n, w in (("c1", 0), ("c2", 0), ("c3", 1), ("r_small", 5), ("r_mid", 12), ("r_big", 30), ("r_huge", 50))}


def base_raw():
    return yaml.safe_load(DEFAULT.read_text(encoding="utf-8"))


def test_check_default_ok_and_bad_values_explained(tmp_path):
    ok, msg = pt.check(DEFAULT)
    assert ok and "small_drop" in msg
    raw = base_raw()
    raw["small_drop"]["confidence"] = 2
    p = tmp_path / "bad.yaml"
    p.write_text(yaml.safe_dump(raw), encoding="utf-8")
    ok, msg = pt.check(p)
    assert not ok and "confidence" in msg
    ok, msg = pt.check(tmp_path / "none.yaml")
    assert not ok


def test_split_is_deterministic_and_respects_groups():
    ids = [f"case{i:03d}" for i in range(100)]
    a1, b1 = pt.split_ids(ids)
    a2, b2 = pt.split_ids(ids)
    assert (a1, b1) == (a2, b2) and a1 | b1 == set(ids) and not a1 & b1
    groups = {i: f"repo{int(i[4:]) // 5}" for i in ids}
    a, b = pt.split_ids(ids, groups)
    for g in set(groups.values()):
        members = {i for i in ids if groups[i] == g}
        assert members <= a or members <= b       # 같은 묶음은 한쪽에만


def test_stat_truth_definition():
    assert not pt.stat_truth(mk("x", 0))
    assert pt.stat_truth(mk("x", 30))              # -25%p, 구간 상한 < 0
    assert not pt.stat_truth(mk("x", 1))           # 한 건: 하락폭 작음


def test_subset_result_recomputes_summary_so_smalldrop_applies():
    res = mk("x", 30)
    ids = {d["case_id"] for d in res["cases_diff"][:60]}
    sub = pt.subset_result(res, ids)
    row = next(r for r in sub["comparison"]["delta"] if r["name"] == "correctness")
    assert row["change"] == pytest.approx(-50.0) and len(sub["cases_diff"]) == 60


def test_calibrate_proposes_within_grid_and_never_touches_files(tmp_path):
    pol_copy = tmp_path / "p.yaml"
    pol_copy.write_text(DEFAULT.read_text(encoding="utf-8"), encoding="utf-8")
    before = pol_copy.read_text(encoding="utf-8")
    rep = pt.calibrate(suite(), base_raw())
    for k, vals in pt.GRID.items():
        assert rep["proposed"][k] in vals
    assert rep["validation"]["proposed"]["n_pos"] + rep["validation"]["proposed"]["n_neg"] == 7
    assert pol_copy.read_text(encoding="utf-8") == before
    text = pt.render(rep)
    assert "제안만 한다" in text and "검증용 절반" in text


def test_calibrate_never_proposes_blocking_controls():
    rep = pt.calibrate(suite(), base_raw())
    assert rep["calibration"]["proposed"]["fp_fail"] == 0


def test_calibrate_warns_when_no_regressions_or_few_results():
    rep = pt.calibrate({"c1": mk("c1", 0), "c2": mk("c2", 0)}, base_raw())
    assert any("무의미" in n for n in rep["notes"]) and any("2개뿐" in n for n in rep["notes"])


def test_user_supplied_truth_is_used():
    s = suite()
    truth = {n: n.startswith("r_") for n in s}
    rep = pt.calibrate(s, base_raw(), truth=truth)
    assert rep["split"]["truth"] == "사용자 제공" and rep["full"]["truth"] == truth


def test_write_copy_refuses_original_and_resets_approval(tmp_path):
    src = tmp_path / "src.yaml"
    raw = base_raw()
    raw["approval"].update(thresholds_approved=True, thresholds_approved_by="someone")
    src.write_text(yaml.safe_dump(raw), encoding="utf-8")
    params = dict(max_drop_pp=2.0, confidence=0.9, always_fail_drop_pp=7.5, min_label_cases=5)
    with pytest.raises(pol.PolicyError):
        pt.write_copy(src, src, params)
    dst = pt.write_copy(src, tmp_path / "out.yaml", params)
    loaded = pol.load(dst)
    assert not loaded.thresholds_approved and loaded.small_drop["confidence"] == 0.9 and loaded.small_drop["always_fail_drop_pp"] == 7.5
    assert next(r for r in loaded.rules if r.metric == "correctness").threshold == 2.0


def test_approve_requires_by_evidence_and_target(tmp_path):
    p = tmp_path / "p.yaml"
    p.write_text(DEFAULT.read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(pol.PolicyError):
        pt.approve(p, "", "ev", thresholds=True)
    with pytest.raises(pol.PolicyError):
        pt.approve(p, "me", "", thresholds=True)
    with pytest.raises(pol.PolicyError):
        pt.approve(p, "me", "ev")


def test_approve_dry_run_then_yes_keeps_comments(tmp_path):
    p = tmp_path / "p.yaml"
    p.write_text(DEFAULT.read_text(encoding="utf-8"), encoding="utf-8")
    before = p.read_text(encoding="utf-8")
    changes, note = pt.approve(p, "홍길동", "reports/10", thresholds=True, dataset_digest="abc123")
    assert p.read_text(encoding="utf-8") == before and "미리보기" in note and changes["thresholds_approved"] == "true"
    pt.approve(p, "홍길동", "reports/10", thresholds=True, dataset_digest="abc123", yes=True)
    after = p.read_text(encoding="utf-8")
    assert "# ARG 기본 release 정책" in after and "# 정답성: 흔들림 범위 밖" in after     # 주석 보존
    loaded = pol.load(p)
    assert loaded.thresholds_approved and loaded.approval["thresholds_approved_by"] == "홍길동"
    assert loaded.approval["dataset_digest"] == "abc123" and loaded.approval["evidence_ref"] == "reports/10"


def test_cli_policy_flow(tmp_path, capsys):
    cmp_paths = []
    for n, r in suite().items():
        f = tmp_path / f"{n}.json"
        f.write_text(json.dumps(r), encoding="utf-8")
        cmp_paths.append(str(f))
    out = tmp_path / "proposal.yaml"
    assert cli.main(["policy", "check", str(DEFAULT)]) == 0
    assert cli.main(["policy", "calibrate", *cmp_paths, "--policy", str(DEFAULT), "--write", str(out)]) == 0
    assert not pol.load(out).thresholds_approved           # 보정은 승인하지 않는다
    assert cli.main(["policy", "calibrate", *cmp_paths, "--policy", str(DEFAULT), "--write", str(DEFAULT)]) == 2   # 원본 덮어쓰기 거부
    assert cli.main(["policy", "approve", str(out), "--by", "me", "--evidence", "ev", "--thresholds"]) == 0
    assert not pol.load(out).thresholds_approved           # --yes 없으면 쓰지 않는다
    assert cli.main(["policy", "approve", str(out), "--by", "me", "--evidence", "ev", "--thresholds", "--yes"]) == 0
    assert pol.load(out).thresholds_approved
    capsys.readouterr()


def test_approve_rewrites_a_folded_multiline_value_without_breaking_yaml(tmp_path):
    """긴 문자열은 yaml.safe_dump 가 여러 줄로 접는다. approve 는 접힌 옛 값의 이어지는 줄까지 지워야 YAML 이 유지된다(2026-11-15 결함)."""
    raw = pol.yaml.safe_load(DEFAULT.read_text(encoding="utf-8"))
    raw["approval"]["evidence_ref"] = "근거 " + "아주 긴 설명 문장 " * 20 + "끝"
    p = tmp_path / "folded.yaml"
    p.write_text(pol.yaml.safe_dump(raw, allow_unicode=True, sort_keys=False, width=60), encoding="utf-8")
    assert "evidence_ref:" in p.read_text(encoding="utf-8") and p.read_text(encoding="utf-8").count("\n") > 20
    changes, msg = pt.approve(p, by="me", evidence="새 근거", thresholds=True, yes=True)
    loaded = pol.load(p)
    assert loaded.thresholds_approved and loaded.approval["evidence_ref"] == "새 근거"
    # 이미 승인된 파일을 다시 승인해도 깨지지 않는다
    pt.approve(p, by="you", evidence="다시 근거 " + "긴 " * 80, thresholds=True, yes=True)
    assert pol.load(p).approval["thresholds_approved_by"] == "you"
