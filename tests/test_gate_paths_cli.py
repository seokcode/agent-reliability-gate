"""시나리오 형식으로 표현할 수 없는 칸을 실제 명령 경로(`arg compare` -> `arg gate`)로 확인한다. 모델 호출 없음.

칸 번호는 docs/measurements/2026-12-21-scenario-gap-table.md 를 따른다. 같은 두 결과에서 한 가지만 바꿔, 그 한 가지가 결정을 바꾸는지 본다.
"""
import copy
import json
import pathlib

import pytest
import yaml

from arg import cli
from arg import policy_resolve as prs
from arg import scenario as sc

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEAM = ROOT / "examples" / "team-policies"


@pytest.fixture
def pair():
    meta, cases = sc.load(ROOT / "scenarios" / "s6-docs-only-normal")
    from arg import checks as chk
    flat, checks = prs.resolve(TEAM / "policies" / "org-baseline.yaml", TEAM / "checks")
    b, h = (chk.apply(sc.build_doc(meta, cases, side), checks) for side in ("base", "head"))
    for d in (b, h):
        d["run"]["evaluator"].update({"judge_model": "judge-a", "judge_prompt_digest": "aaaa", "max_input_chars": 6000})
    return b, h, sc._assume_approved(flat, b["run"]["dataset"]["digest"])


def _gate(tmp_path, b, h, flat):
    for n, d in (("b.json", b), ("h.json", h)):
        (tmp_path / n).write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "p.yaml").write_text(yaml.safe_dump(flat, allow_unicode=True), encoding="utf-8")
    assert cli.main(["compare", str(tmp_path / "b.json"), str(tmp_path / "h.json"), "--out-dir", str(tmp_path), "--name", "c"]) == 0
    code = cli.main(["gate", str(tmp_path / "c.json"), "--policy", str(tmp_path / "p.yaml"), "--out", str(tmp_path / "d.json")])
    return code, json.loads((tmp_path / "d.json").read_text(encoding="utf-8"))


def test_unchanged_pair_passes(tmp_path, pair):
    code, d = _gate(tmp_path, *pair)
    assert (code, d["decision"]) == (0, "pass"), d["reasons"]


def _set(*path, value):
    def f(h):
        o = h
        for k in path[:-1]:
            o = o[k]
        o[path[-1]] = value
    return f


def _truncated(h):
    h["run"]["evaluator"]["max_input_chars"] = 3000
    h["summary"].setdefault("usage", {})["input_truncated_rate"] = 0.25


def _check_digest(h):
    h["run"]["evaluator"]["checks"][0]["digest"] = "0" * 12


@pytest.mark.parametrize("cell,change,word", [
    ("13 데이터셋", _set("run", "dataset", "digest", value="ffffffffffffffff"), "데이터셋이 다름"),
    ("14 판정 모델", _set("run", "evaluator", "judge_model", value="judge-b"), "판정 모델이 다름"),
    ("14 판정 프롬프트", _set("run", "evaluator", "judge_prompt_digest", value="bbbb"), "판정 프롬프트가 다름"),
    ("14 반복 횟수", _set("run", "repeats", value=1), "반복 횟수가 다름"),
    ("14 러너", _set("run", "evaluator", "runner", value="other"), "평가 러너가 다름"),
    ("15 평가 템플릿", _check_digest, "평가 템플릿"),
    ("16 입력 잘림", _truncated, "입력 길이 상한"),
])
def test_not_comparable_is_blocked(tmp_path, pair, cell, change, word):
    b, h, flat = pair
    change(h)
    code, d = _gate(tmp_path, b, h, flat)
    assert code == 1 and d["decision"] == "fail", (cell, d["reasons"])
    assert any(word in r["message"] for r in d["reasons"]), (cell, d["reasons"])


def test_missing_required_metric_is_blocked(tmp_path, pair):             # 칸 17
    b, h, flat = pair
    h["summary"]["metrics"] = [m for m in h["summary"]["metrics"] if m["name"] != "correctness"]
    code, d = _gate(tmp_path, b, h, flat)
    assert code == 1 and d["decision"] in ("fail", "not_ready"), d["reasons"]


@pytest.mark.parametrize("text", ["{", "[]", "{}", '{"base": {}, "head": {}}'])
def test_broken_comparison_never_passes(tmp_path, pair, text):            # 칸 18
    (tmp_path / "p.yaml").write_text(yaml.safe_dump(pair[2], allow_unicode=True), encoding="utf-8")
    (tmp_path / "c.json").write_text(text, encoding="utf-8")
    assert cli.main(["gate", str(tmp_path / "c.json"), "--policy", str(tmp_path / "p.yaml")]) != 0


@pytest.mark.parametrize("line,word", [
    ("{", "2번째 줄"), ("[1]", "2번째 줄"), ('{"id": "b", "category": "other"}', "evidence"), ('{"category": "other", "evidence": "x"}', "id"),
    ('{"id": "b", "evidence": "x", "expected_root_cause": "other"}', "category"),       # 예전에는 호출이 다 끝난 뒤 지문 계산에서 죽었다
    ('{"id": "b", "category": "other", "evidence": null, "expected_root_cause": "other"}', "evidence"),
    ('{"id": "b", "category": "other", "evidence": "x", "expected_root_cause": "other", "accept": 5}', "accept"),
    ("\ucf00\uc774\uc2a4".encode("cp949"), "utf-8"),
])
def test_broken_cases_file_is_reported_before_any_call(tmp_path, monkeypatch, capsys, line, word):      # 칸 18
    monkeypatch.syspath_prepend(str(tmp_path))
    (tmp_path / "ent_gate.py").write_text("def run(log):\n    raise AssertionError('called')\n", encoding="utf-8")
    good = {"id": "a", "category": "other", "expected_root_cause": "other", "evidence": "x"}
    (tmp_path / "cases.jsonl").write_bytes(json.dumps(good).encode() + b"\n" + (line if isinstance(line, bytes) else line.encode()) + b"\n")
    (tmp_path / "labels.json").write_text('["other"]', encoding="utf-8")
    out = tmp_path / "r.json"
    rc = cli.main(["run", "--ref", "head", "--entry", "ent_gate:run", "--cases", str(tmp_path / "cases.jsonl"), "--judge", "none",
                   "--cross-judge", "none", "--no-trace", "--out", str(out)])
    assert rc == 2 and not out.exists()
    assert word in capsys.readouterr().err


def test_low_judge_agreement_and_pending_review_need_a_person(tmp_path, pair):     # 칸 20, 21
    b, h, flat = pair
    for d in (b, h):
        d["run"]["evaluator"].update({"judge_cross_model": "judge-x", "judge_cross_agreement": {"n": 40, "agreement": 0.6, "kappa": 0.2}})
    assert _gate(tmp_path, b, h, flat)[1]["decision"] == "pass"            # 팀 기준이 없으면 표시만 한다
    code, d = _gate(tmp_path, b, h, {**flat, "judge_reliability": {"min_kappa": 0.6, "on_below": "require_approval"}})
    assert code == 1 and d["decision"] == "warn" and d["requires_approval"], d["reasons"]
    h2 = copy.deepcopy(h)
    h2["cases"][0]["human_review"] = {"status": "pending", "reason": "high-risk category", "cause": "high_risk"}
    code, d = _gate(tmp_path, b, h2, {**flat, "human_review": {"on_pending": "require_approval", "causes": ["high_risk"]}})
    assert code == 1 and d["requires_approval"], d["reasons"]


def test_example_org_policy_flags_a_lost_rare_label(tmp_path, pair):       # 칸 3
    """전체 정답률은 거의 그대로인데 드문 라벨 하나를 잃은 PR. 2026-12-24 실측: 이 규칙이 없으면 36쌍 중 35쌍이 PASS 였다."""
    b, h, flat = pair
    for d, macro in ((b, 0.89), (h, 0.73)):
        d["summary"]["metrics"].append({"name": "correctness_macro", "mean": macro, "stddev": 0.002, "n": 24, "unit": "ratio",
                                        "direction": "higher_is_better", "source": "rule"})
    code, d = _gate(tmp_path, b, h, flat)
    assert (code, d["decision"]) == (0, "warn") and any(r["rule"] == "metric.correctness_macro" for r in d["reasons"]), d["reasons"]


def test_observe_records_the_real_decision_and_can_stop_on_broken_evaluation(tmp_path, pair):      # 칸 24
    b, h, flat = pair
    h["run"]["dataset"]["digest"] = "f" * 16
    code, d = _gate(tmp_path, b, h, {**flat, "mode": "observe"})
    assert code == 0 and d["decision"] == "fail", d                            # 관찰 모드는 막지 않고 기록한다
    code, d = _gate(tmp_path, b, h, {**flat, "mode": "observe", "observe_integrity": "block"})
    assert code == 1 and d["decision"] == "fail", d


@pytest.mark.parametrize("body", [                                         # 칸 25: 팀이 조직 기준을 푸는 시도
    "rules:\n  remove: [pii_exposure]\n",
    "rules:\n  override:\n    - metric: pii_exposure\n      max_value: 5\n",
    "mode: observe\n",
])
def test_team_cannot_loosen_locked_org_policy(tmp_path, pair, body):
    org = yaml.safe_load((TEAM / "policies" / "org-baseline.yaml").read_text(encoding="utf-8"))
    org["allow_team_observe"] = False
    (tmp_path / "org-baseline.yaml").write_text(yaml.safe_dump(org, allow_unicode=True), encoding="utf-8")
    (tmp_path / "team.yaml").write_text("version: 1\nname: team\ninherit: org-baseline\n" + body, encoding="utf-8")
    (tmp_path / "c.json").write_text("{}", encoding="utf-8")
    assert cli.main(["gate", str(tmp_path / "c.json"), "--policy", str(tmp_path / "team.yaml"), "--checks-dir", str(TEAM / "checks")]) == 2
