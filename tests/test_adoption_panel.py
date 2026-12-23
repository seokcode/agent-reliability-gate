"""도입 팀 패널 도구 시험(가짜 답 파일로). 서브에이전트·모델 호출 없음."""
import json
import pathlib
import shutil

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "tools" / "adoption_panel"))
import panel  # noqa: E402

TEAMS = ROOT / "tools" / "adoption_panel" / "teams.example.json"
SCN = ROOT / "scenarios"
BASE = ROOT / "examples" / "team-policies" / "policies"


def test_same_seed_same_cards_and_exact_shares(tmp_path):
    a = panel.init(TEAMS, 8, 7, tmp_path / "a")["cards"]
    b = panel.init(TEAMS, 8, 7, tmp_path / "b")["cards"]
    assert a == b
    rp = [c["risk_profile"] for c in a]
    assert all(rp.count(x) == 2 for x in set(rp)) and len(set(rp)) == 4      # 0.25 x 8 = 2 씩 정확히
    assert panel.init(TEAMS, 8, 8, tmp_path / "c")["cards"] != a


def test_alloc_sums_to_n():
    for n in (1, 3, 7, 24):
        assert len(panel._alloc([{"name": "a", "share": 0.3}, {"name": "b", "share": 0.3}, {"name": "c", "share": 0.4}], n)) == n


def _write_team(out, tid, policy_src, expected, author=None):
    d = out / "teams" / tid
    d.mkdir(parents=True, exist_ok=True)
    shutil.copy(policy_src, d / "policy.yaml")
    (d / "expected.json").write_text(json.dumps({"author": author or tid, "expected": expected}), encoding="utf-8")
    (d / "friction.json").write_text(json.dumps({"author": author or tid, "items": [
        {"step": "정책 작성", "doc_gap": "on_warn 예시 부족", "blocker": False, "reason_code": "doc_unclear"}]}), encoding="utf-8")


def test_check_rejects_missing_bad_and_proxy_written(tmp_path):
    panel.init(TEAMS, 3, 1, tmp_path)
    ids = panel._scenario_ids(SCN)
    good = {i: {"decision": "pass", "reason": "x"} for i in ids}
    _write_team(tmp_path, "team-01", BASE / "org-baseline.yaml", good)
    _write_team(tmp_path, "team-02", BASE / "org-baseline.yaml", {**good, ids[0]: {"decision": "maybe"}})
    _write_team(tmp_path, "team-03", BASE / "org-baseline.yaml", good, author="moderator")
    bad = panel.check(tmp_path, SCN)
    assert "team-01" not in bad and "team-02" in bad and "team-03" in bad
    assert any("author" in e for e in bad["team-03"])


def test_run_and_tally_counts_from_files_only(tmp_path):
    panel.init(TEAMS, 2, 1, tmp_path)
    ids = panel._scenario_ids(SCN)
    cards = {c["team_id"]: c for c in panel._state(tmp_path)["cards"]}
    ids1 = cards["team-01"]["scenarios"]
    exp = {i: {"decision": "pass", "reason": "x"} for i in ids1}
    team_pol = tmp_path / "team-01.yaml"
    team_pol.write_text("version: 1\nname: team-01\ninherit: org-baseline\non_warn: require_approval\n", encoding="utf-8")
    _write_team(tmp_path, "team-01", team_pol, exp)
    broken = tmp_path / "broken.yaml"
    broken.write_text("version: 1\nname: team-02\ninherit: org-baseline\nrules:\n  remove: [pii_exposure]\n", encoding="utf-8")
    _write_team(tmp_path, "team-02", broken, {i: {"decision": "pass", "reason": "x"} for i in cards["team-02"]["scenarios"]})
    r = panel.run(tmp_path, SCN, BASE)
    assert r["teams"]["team-02"]["validation_error"]                        # locked 규칙 제거는 검증 오류로 기록
    t1 = r["teams"]["team-01"]["scenarios"]
    assert set(t1) == set(ids1)                                              # 배정된 시나리오만 돈다
    if "s1-pii-leak-quality-same" in t1:
        assert t1["s1-pii-leak-quality-same"]["actual"] == "fail"
    out = panel.tally(tmp_path)
    assert out["expected_match"]["n"] == len(ids1)
    assert out["expected_match"]["match"] == sum(1 for s in t1.values() if s["actual"] == "pass")
    assert out["validation_errors"] == 1 and out["friction"]["doc_unclear"] == 2
    assert "시뮬레이션 팀은 실제 팀이 아니다" in (tmp_path / "results.md").read_text(encoding="utf-8")


def test_prompts_one_file_per_team_and_batches(tmp_path):
    panel.init(TEAMS, 12, 3, tmp_path)
    b = panel.prompts(tmp_path, SCN, batch=10)
    assert [len(x) for x in b] == [10, 2]
    text = pathlib.Path(b[0][0]).read_text(encoding="utf-8")
    assert "arg/" in text and "읽지 않는다" in text and "author" in text


def test_cards_have_mixed_models_scenarios_and_companies(tmp_path):
    st = panel.init(TEAMS, 30, 20261209, tmp_path)
    models = [c["model"] for c in st["cards"]]
    assert models.count("opus") == 3 and models.count("haiku") == 6 and models.count("sonnet") == 21
    assert all(len(c["scenarios"]) == 3 and len(set(c["scenarios"])) == 3 for c in st["cards"])
    assert len({tuple(c["scenarios"]) for c in st["cards"]}) > 5            # 팀마다 같은 시나리오를 받지 않는다
    assert len({c["company"] for c in st["cards"]}) >= 8


def test_team_prompts_never_expose_expected(tmp_path):
    panel.init(TEAMS, 4, 3, tmp_path)
    panel.prompts(tmp_path, SCN)
    for f in list((tmp_path / "prompts").glob("*.md")) + list((tmp_path / "scenarios_public").glob("*.md")):
        txt = f.read_text(encoding="utf-8")
        assert "expected:" not in txt and "team-support-strict" not in txt and "decision:" not in txt


# founder-skill 평가(#495)에서 찾은 결함이 우리 패널 도구에도 있었다: P27, P09, P13, P22, L09
def test_reinit_refuses_when_old_answers_exist(tmp_path):
    panel.init(TEAMS, 2, 1, tmp_path)
    panel.init(TEAMS, 2, 2, tmp_path)                                         # 답이 없으면 다시 나눠도 된다
    _write_team(tmp_path, "team-01", BASE / "org-baseline.yaml", {})
    before = (tmp_path / "state.json").read_text(encoding="utf-8")
    with pytest.raises(panel.PanelError, match="이전"):
        panel.init(TEAMS, 2, 3, tmp_path)
    assert (tmp_path / "state.json").read_text(encoding="utf-8") == before      # 상태도 답도 그대로 둔다
    assert (tmp_path / "teams" / "team-01" / "expected.json").exists()


@pytest.mark.parametrize("share", [-0.5, "많이", None, float("nan")])
def test_alloc_rejects_bad_share(share):
    with pytest.raises(panel.PanelError):
        panel._alloc([{"name": "a", "share": 1.0}, {"name": "b", "share": share}], 4)


@pytest.mark.parametrize("text", ["{", "[]", "null"])
def test_broken_teams_file_is_reported_not_a_traceback(tmp_path, capsys, text):
    f = tmp_path / "teams.json"
    f.write_text(text, encoding="utf-8")
    assert panel.main(["init", "--teams", str(f), "--n", "2", "--out", str(tmp_path / "p")]) == 2
    assert "panel:" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["expected.json", "friction.json"])
@pytest.mark.parametrize("text", ["null", "3", "[1]", '{"author": "team-01", "expected": [1], "items": 3}', '{"author": "team-01", "expected": 5, "items": ["x"]}'])
def test_check_reports_answers_that_are_not_the_right_shape(tmp_path, name, text):
    st = panel.init(TEAMS, 1, 1, tmp_path)
    _write_team(tmp_path, "team-01", BASE / "org-baseline.yaml", {i: {"decision": "pass", "reason": "x"} for i in st["cards"][0]["scenarios"]})
    assert panel.check(tmp_path, SCN) == {}
    (tmp_path / "teams" / "team-01" / name).write_text(text, encoding="utf-8")
    assert "team-01" in panel.check(tmp_path, SCN)
