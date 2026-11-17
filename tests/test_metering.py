"""토큰 미터링(#130): 토큰 지표·태그·전후 한 줄·정책 budget·실행 가드·arg usage 집계·예산 검사.
채점 라이브러리와 모델 호출 없이 고정 fixture 와 합성 raw 만 쓴다. 규칙: 가격을 모르면 0 이 아니라 '모름'."""
from __future__ import annotations

import copy
import datetime as dt
import json
import pathlib

import pytest

from arg import adapter, cli, compare as cp, policy as pol, usage as us
from arg.budget import BudgetExceeded, BudgetGuard

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASE = json.loads((ROOT / "ci" / "fixtures" / "base.json").read_text(encoding="utf-8"))


# ----------------------------------------------------------------------------- 만들기
def raw(prompt_tokens=100, completion_tokens=20, cost=None, priced=False, run_id="r1", tags=None, judge=None, n=2):
    calls = [{"case_id": f"c{i}", "rep": 1, "gen_name": f"g{i}", "text": "oom_killed", "latency_ms": 100.0,
              "cost_header": cost, "category": "infra", "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
              "label": "oom_killed", "judge_scores": {"correctness": {"score": 1.0, "success": True}, "evidence": {"score": 0.8}}}
             for i in range(n)]
    cfg = {"ref": "base", "cases_file": "x", "cases_digest": "d", "dataset_id": "ci", "model": "m", "prompt": "p",
           "repeats": 1, "n_cases": n, "judge_model": "judge", "runner": "deepeval", "max_tokens": 120, "temperature": 0.0,
           "agent_price_registered": priced, "created_at": "2026-11-03T00:00:00Z", "run_id": run_id}
    if tags:
        cfg["tags"] = tags
    return {"config": cfg, "calls": calls,
            "judge_usage": judge or {"calls": 0, "cost": 0.0, "cost_known": True, "prompt_tokens": 0, "completion_tokens": 0}}


def result(**kw):
    d = adapter.convert(raw(**kw), "base", kw.get("run_id", "r1"))
    adapter.validate(d)
    return d


# ----------------------------------------------------------------------------- 어댑터
def test_adapter_emits_tokens_metric_usage_totals_and_tags():
    d = result(tags={"team": "platform", "agent": "triage"}, cost=0.001, priced=True)
    assert d["run"]["tags"] == {"team": "platform", "agent": "triage"}
    tok = next(m for m in d["cases"][0]["metrics"] if m["name"] == "tokens")
    assert tok["value"] == 120 and tok["unit"] == "count"
    assert next(m for m in d["summary"]["metrics"] if m["name"] == "tokens")["mean"] == 120
    u = d["summary"]["usage"]
    assert (u["n_calls"], u["total_prompt_tokens"], u["total_completion_tokens"], u["total_tokens"]) == (2, 200, 40, 240)
    assert u["total_cost"] == pytest.approx(0.002)


def test_unknown_price_gives_null_total_cost_not_zero():
    assert result(cost=None, priced=False)["summary"]["usage"]["total_cost"] is None
    assert result(cost=None, priced=True)["summary"]["usage"]["total_cost"] is None      # 가격 등록이어도 비용 헤더가 없으면 모름


def test_bad_tag_values_are_rejected_by_schema():
    with pytest.raises(Exception):
        adapter.validate(adapter.convert(raw(tags={"team": "Has Space"}), "base", "r1"))


def test_judge_tokens_recorded_and_null_for_old_raw_files():
    d = result(judge={"calls": 1, "cost": 0.0, "cost_known": True, "prompt_tokens": 30, "completion_tokens": 10})
    assert d["run"]["evaluator"]["judge_tokens"] == 40
    assert result(judge={"calls": 1, "cost": 0.0, "cost_known": True})["run"]["evaluator"]["judge_tokens"] is None


# ----------------------------------------------------------------------------- 비교 / 한 줄
def _doc(tokens, cost, corr=0.9):
    d = copy.deepcopy(BASE)
    hi, lo = "higher_is_better", "lower_is_better"
    vals = [("correctness", corr, "ratio", hi), ("evidence", 0.8, "score_0_1", hi), ("safety", 1.0, "ratio", hi),
            ("latency", 1000.0, "ms", lo), ("tokens", tokens, "count", lo), ("cost", cost, "usd", lo)]
    d["summary"]["metrics"] = [{"name": n, "mean": v, "stddev": 0.0, "n": 72, "unit": u, "direction": di, "source": "test"}
                               for n, v, u, di in vals]
    return d


def test_compare_has_tokens_row_and_one_line_with_tokens_and_cost():
    c = cp.compare(_doc(1000, 0.001), _doc(650, 0.0007))["comparison"]
    row = next(r for r in c["delta"] if r["name"] == "tokens")
    assert round(row["change"]) == -35
    line = cp.one_line(c, "pass")
    assert "품질 90→90" in line and "토큰 −35%" in line and "비용 −30%" in line and line.endswith("판정 PASS")
    assert any("토큰 절감 후보" in a for a in c["advisory"])


def test_one_line_never_claims_savings_when_price_is_unknown():
    c = cp.compare(_doc(1000, None), _doc(650, None))["comparison"]
    line = cp.one_line(c)
    assert "비용 모름" in line and "절감" not in line and "토큰 −35%" in line


def test_old_results_without_tokens_still_compare():
    c = cp.compare(BASE, BASE)["comparison"]
    assert all(r["name"] != "tokens" for r in c["delta"]) and "토큰 미측정" in cp.one_line(c)


def test_token_drop_with_quality_drop_gets_a_warning_advisory():
    c = cp.compare(_doc(1000, 0.001, 0.95), _doc(600, 0.0006, 0.60))["comparison"]
    assert any("절감이 품질을 깎은 것인지" in a for a in c["advisory"])


# ----------------------------------------------------------------------------- 정책 budget / tokens 규칙
def _policy(budget=None, approved=True):
    raw_ = pol.yaml.safe_load((ROOT / "policies" / "default.yaml").read_text(encoding="utf-8"))
    raw_["approval"] = {"dataset_digest": BASE["run"]["dataset"]["digest"] if approved else None, "thresholds_approved": approved}
    if budget:
        raw_["budget"] = budget
    return pol.load(raw_)


def _cmp(head_total_tokens=1000, head_cost=0.5, judge_cost=0.1, judge_tokens=200, judge_calls=1):
    b, h = _doc(1000, 0.001), _doc(1000, 0.001)
    h["summary"]["usage"] = {**h["summary"].get("usage", {}), "total_tokens": head_total_tokens, "total_cost": head_cost}
    h["run"]["evaluator"] = {**h["run"]["evaluator"], "judge_cost_usd": judge_cost, "judge_tokens": judge_tokens, "judge_calls": judge_calls}
    return cp.compare(b, h)


def test_tokens_rule_warns_when_tokens_grow_past_threshold():
    out = pol.decide(cp.compare(_doc(1000, 0.001), _doc(1600, 0.001)), _policy())
    assert out["decision"] == "warn" and any(r["rule"] == "metric.tokens" for r in out["reasons"])


def test_budget_tokens_include_judge_and_block_when_approved():
    out = pol.decide(_cmp(head_total_tokens=1000, judge_tokens=200), _policy({"max_run_tokens": 1100}))
    assert out["decision"] == "fail"
    assert any(r["rule"] == "budget.run_tokens" and "1,200" in r["message"] for r in out["reasons"])
    assert pol.decide(_cmp(), _policy({"max_run_tokens": 5000}))["decision"] == "pass"


def test_budget_cost_exceeded_and_within():
    assert pol.decide(_cmp(head_cost=0.5, judge_cost=0.1), _policy({"max_run_cost_usd": 0.5}))["decision"] == "fail"       # 0.6 > 0.5
    assert pol.decide(_cmp(head_cost=0.5, judge_cost=0.1), _policy({"max_run_cost_usd": 1.0}))["decision"] == "pass"


def test_budget_cost_unknown_is_not_ready_never_pass():
    for kw in ({"head_cost": None}, {"judge_cost": None}):
        out = pol.decide(_cmp(**kw), _policy({"max_run_cost_usd": 100}))
        assert out["decision"] == "not_ready", out["reasons"]
    # 판정 호출이 없으면 판정 비용은 0 으로 확정된다
    assert pol.decide(_cmp(judge_cost=None, judge_calls=0), _policy({"max_run_cost_usd": 100}))["decision"] == "pass"


def test_budget_violation_is_enforced_even_before_approval():
    """방안 A(2026-11-18): 사용자가 정한 상한은 승인 전에도 적용한다(기본 심각도 fail)."""
    out = pol.decide(_cmp(), _policy({"max_run_tokens": 10}, approved=False))
    assert out["decision"] == "fail"
    assert any(r["rule"] == "budget.run_tokens" and r["enforced"] is True for r in out["reasons"])


@pytest.mark.parametrize("bad", [{"max_run_tokens": 0}, {"max_run_cost_usd": -1}, {"nope": 1}, {"max_run_tokens": 5, "severity": "x"}, {"max_run_tokens": True}])
def test_invalid_budget_in_policy_is_rejected(bad):
    with pytest.raises(pol.PolicyError):
        _policy(bad)


# ----------------------------------------------------------------------------- 실행 가드
def test_guard_stops_on_tokens_and_counts_calls():
    g = BudgetGuard(max_tokens=100)
    g.check(); g.add(40, 20, None)
    g.check(); g.add(30, 20, None)           # 110 >= 100
    with pytest.raises(BudgetExceeded, match="토큰 상한"):
        g.check()
    assert g.calls == 2


def test_guard_cost_needs_known_cost_and_stops():
    g = BudgetGuard(max_cost_usd=0.01)
    g.add(1, 1, 0.004); g.check()
    g.add(1, 1, 0.007)
    with pytest.raises(BudgetExceeded, match="비용 상한"):
        g.check()
    with pytest.raises(BudgetExceeded, match="알 수 없다"):
        BudgetGuard(max_cost_usd=1).add(1, 1, None)


@pytest.mark.parametrize("kw", [{"max_cost_usd": 0}, {"max_tokens": -1}, {"max_tokens": True}])
def test_guard_rejects_nonpositive_limits(kw):
    with pytest.raises(ValueError):
        BudgetGuard(**kw)


def test_run_cli_rejects_bad_team_tag_before_any_model_call(capsys):
    code = cli.main(["run", "--ref", "base", "--model", "m", "--prompt", "p", "--team", "Bad Team"])
    assert code == 2 and "--team" in capsys.readouterr().err


# ----------------------------------------------------------------------------- arg usage
def write(tmp_path, name, doc):
    p = tmp_path / name
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


def run_doc(tmp_path, name, run_id, when, team="platform", agent="triage", cost=0.001, priced=True, judge=None, **kw):
    raw_ = raw(run_id=run_id, tags={"team": team, "agent": agent}, cost=cost, priced=priced, judge=judge, **kw)
    raw_["config"]["created_at"] = when
    d = adapter.convert(raw_, "base", run_id)
    adapter.validate(d)
    return write(tmp_path, name, d)


def test_usage_aggregates_by_team_and_agent_and_dedupes(tmp_path):
    run_doc(tmp_path, "a.json", "r1", "2026-11-03T01:00:00Z")
    run_doc(tmp_path, "a_copy.json", "r1", "2026-11-03T01:00:00Z")                  # 같은 실행의 복사본: 한 번만
    run_doc(tmp_path, "b.json", "r2", "2026-11-03T02:00:00Z", team="search")
    runs, _, _, skipped = us.load([tmp_path])
    rows = us.aggregate(runs, ("team",))
    by = {r["key"]["team"]: r for r in rows}
    assert by["platform"]["runs"] == 1 and by["platform"]["calls"] == 2 and by["platform"]["tokens"] == 240
    assert by["platform"]["cost_usd"] == pytest.approx(0.002) and by["platform"]["cost_status"] == "measured"
    assert by["search"]["runs"] == 1 and not skipped


def test_usage_unknown_price_is_unknown_not_zero_and_mixed_is_a_lower_bound(tmp_path):
    run_doc(tmp_path, "known.json", "r1", "2026-11-03T01:00:00Z", team="x", cost=0.001, priced=True)
    run_doc(tmp_path, "unk.json", "r2", "2026-11-03T02:00:00Z", team="x", cost=None, priced=False)
    run_doc(tmp_path, "only_unk.json", "r3", "2026-11-03T03:00:00Z", team="y", cost=None, priced=False)
    rows = {r["key"]["team"]: r for r in us.aggregate(us.load([tmp_path])[0], ("team",))}
    assert rows["x"]["cost_status"] == "partial" and rows["x"]["cost_usd"] == pytest.approx(0.002) and rows["x"]["cost_unknown_runs"] == 1
    assert rows["y"]["cost_status"] == "unknown" and rows["y"]["cost_usd"] is None
    assert "모름" in us.table(list(rows.values()), ("team",))


def test_usage_window_filters_by_created_at(tmp_path):
    run_doc(tmp_path, "a.json", "r1", "2026-10-01T00:00:00Z")
    run_doc(tmp_path, "b.json", "r2", "2026-11-03T00:00:00Z")
    runs = us.load([tmp_path])[0]
    rows = us.aggregate(runs, ("team",), since=us._parse_ts("2026-11-01"), until=us._parse_ts("2026-12-01"))
    assert rows[0]["runs"] == 1


def test_usage_skips_unreadable_and_foreign_files(tmp_path):
    (tmp_path / "bad.json").write_text("{not json", encoding="utf-8")
    write(tmp_path, "other.json", {"hello": 1})
    write(tmp_path, "x.raw.json", {"config": {}})
    runs, _, _, skipped = us.load([tmp_path])
    assert runs == [] and len(skipped) == 2
    with pytest.raises(us.UsageError):
        us.load([tmp_path / "missing"])


def test_savings_count_only_comparisons_with_a_passing_gate(tmp_path):
    base = adapter.convert(raw(run_id="b1", tags={"team": "t1", "agent": "a1"}, prompt_tokens=200, cost=0.002, priced=True), "base", "b1")
    head = adapter.convert(raw(run_id="h1", tags={"team": "t1", "agent": "a1"}, prompt_tokens=100, cost=0.001, priced=True), "head", "h1")
    cmp_ = cp.compare(base, head)
    cmp_["head"]["tags"] = {"team": "t1", "agent": "a1"}
    gate_ok = {"decision": "pass", "policy": {}, "reasons": [], "compared": {"base_run_id": "b1", "head_run_id": "h1"}}
    gate_bad = {**gate_ok, "decision": "fail"}
    assert us.savings([cmp_], [gate_bad]) == [] and us.savings([cmp_], []) == []
    s = us.savings([cmp_], [gate_ok], monthly_calls=1000)[0]
    assert s["tokens_per_call_delta"] == pytest.approx(-100) and s["cost_per_call_delta"] == pytest.approx(-0.001)
    assert s["monthly_tokens_delta"] == pytest.approx(-100000) and s["assumed_monthly_calls"] == 1000
    assert "monthly_tokens_delta" not in us.savings([cmp_], [gate_ok])[0]               # 월간 가정이 없으면 계산하지 않는다


# ----------------------------------------------------------------------------- 예산 파일 검사
NOW = dt.datetime(2026, 11, 18, 12, 0, tzinfo=dt.timezone.utc)


@pytest.mark.parametrize("period,start,end", [
    ("day", "2026-11-18", "2026-11-19"), ("week", "2026-11-16", "2026-11-23"), ("month", "2026-11-01", "2026-12-01")])
def test_period_windows(period, start, end):
    s, e = us.period_window(period, NOW)
    assert (s.date().isoformat(), e.date().isoformat()) == (start, end)


def test_december_month_window_rolls_over_year():
    assert us.period_window("month", dt.datetime(2026, 12, 5, tzinfo=dt.timezone.utc))[1].date().isoformat() == "2027-01-01"


def _budgets(tmp_path, items):
    import yaml
    p = tmp_path / "budgets.yaml"
    p.write_text(yaml.safe_dump({"version": 1, "budgets": items}), encoding="utf-8")
    return us.load_budgets(p)


def test_budget_check_ok_exceeded_and_unknown(tmp_path):
    run_doc(tmp_path, "a.json", "r1", "2026-11-17T01:00:00Z", team="platform", cost=0.001, priced=True)        # 토큰 240, 비용 0.002
    run_doc(tmp_path, "b.json", "r2", "2026-11-17T02:00:00Z", team="search", cost=None, priced=False)
    runs = us.load([tmp_path])[0]
    got = {c["name"]: c for c in us.check_budgets(runs, _budgets(tmp_path, [
        {"name": "ok", "team": "platform", "period": "month", "max_tokens": 1000, "max_cost_usd": 1},
        {"name": "over", "team": "platform", "period": "month", "max_tokens": 100},
        {"name": "price-unknown", "team": "search", "period": "month", "max_cost_usd": 1},
        {"name": "other-month", "team": "platform", "period": "day", "max_tokens": 1}]), NOW)}
    assert got["ok"]["status"] == "ok"
    assert got["over"]["status"] == "exceeded" and "240" in got["over"]["reasons"][0]
    assert got["price-unknown"]["status"] == "unknown" and "하한" in got["price-unknown"]["reasons"][0]
    assert got["other-month"]["status"] == "ok" and got["other-month"]["runs"] == 0       # 어제 실행은 오늘 창 밖


@pytest.mark.parametrize("bad", [
    [{"name": "x", "period": "year", "max_tokens": 1}], [{"name": "x", "period": "day"}], [{"period": "day", "max_tokens": 1}],
    [{"name": "x", "period": "day", "max_tokens": 0}], [{"name": "x", "period": "day", "max_tokens": 1, "typo": 1}]])
def test_invalid_budget_files_are_rejected(tmp_path, bad):
    with pytest.raises(us.UsageError):
        _budgets(tmp_path, bad)


# ----------------------------------------------------------------------------- CLI
def test_usage_cli_table_json_and_budget_exit_codes(tmp_path, capsys):
    run_doc(tmp_path, "a.json", "r1", "2026-11-17T01:00:00Z")
    assert cli.main(["usage", str(tmp_path)]) == 0
    assert "platform" in capsys.readouterr().out
    assert cli.main(["usage", str(tmp_path), "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["groups"][0]["tokens"] == 240
    import yaml
    b = tmp_path / "b.yaml"
    b.write_text(yaml.safe_dump({"version": 1, "budgets": [{"name": "t", "period": "month", "max_tokens": 10}]}), encoding="utf-8")
    assert cli.main(["usage", str(tmp_path / "a.json"), "--budgets", str(b), "--check", "--now", "2026-11-18T00:00:00Z"]) == 1
    b.write_text(yaml.safe_dump({"version": 1, "budgets": [{"name": "t", "period": "month", "max_tokens": 10 ** 9}]}), encoding="utf-8")
    assert cli.main(["usage", str(tmp_path / "a.json"), "--budgets", str(b), "--check", "--now", "2026-11-18T00:00:00Z"]) == 0
    assert cli.main(["usage", str(tmp_path / "a.json"), "--check"]) == 2                    # 예산 파일 없음
    assert cli.main(["usage", str(tmp_path / "nope.json")]) == 2
    assert cli.main(["usage", str(tmp_path), "--group", "colour"]) == 2


def test_gate_output_records_which_runs_it_judged(tmp_path):
    base, head = _doc(1000, 0.001), _doc(900, 0.001)
    cmp_path = write(tmp_path, "cmp.json", cp.compare(base, head))
    out = tmp_path / "g.json"
    cli.main(["gate", str(cmp_path), "--policy", str(ROOT / "policies" / "default.yaml"), "--out", str(out), "--allow-not-ready"])
    g = json.loads(out.read_text(encoding="utf-8"))
    assert g["compared"] == {"base_run_id": base["run"]["run_id"], "head_run_id": head["run"]["run_id"]}


def test_report_with_gate_prints_decision_in_the_one_liner(tmp_path, capsys):
    cmp_path = write(tmp_path, "cmp.json", cp.compare(_doc(1000, 0.001), _doc(650, 0.0007)))
    g = write(tmp_path, "g.json", {"decision": "warn", "policy": {}, "reasons": []})
    assert cli.main(["report", str(cmp_path), "--format", "summary", "--gate", str(g)]) == 0
    out = capsys.readouterr().out
    assert "토큰 −35%" in out and "판정 WARN" in out


# ----------------------------------------------------------------------------- 교차 판정 사용량(실데이터 검증에서 발견: 교차 판정 토큰이 기록되지 않아 사용량이 적게 나왔다)
def _with_cross(cross_usage):
    r = raw(judge={"calls": 2, "cost": 0.0, "cost_known": True, "prompt_tokens": 30, "completion_tokens": 10})
    r["config"].update({"cross_judge_model": "judge-b", "cross_labels": ["oom_killed"], "cross_status": "ok"})
    r["judge_cross_usage"] = cross_usage
    d = adapter.convert(r, "base", "r1")
    adapter.validate(d)
    return d


def test_cross_judge_tokens_are_recorded_and_counted_in_usage(tmp_path):
    d = _with_cross({"calls": 1, "cost": 0.0, "cost_known": True, "prompt_tokens": 7, "completion_tokens": 3})
    assert d["run"]["evaluator"]["judge_cross_tokens"] == 10
    write(tmp_path, "x.json", d)
    rec = us.load([tmp_path])[0][0]
    assert rec["judge_tokens"] == 40 + 10
    row = us.aggregate([rec], ("team",))[0]
    assert row["tokens"] == 240 + 50 and row["agent_tokens"] == 240 and row["judge_tokens"] == 50


def test_cross_judge_without_token_counters_is_unknown_not_zero(tmp_path):
    d = _with_cross({"calls": 1, "cost": 0.0, "cost_known": True})        # older raw: no token counters for the cross judge
    assert d["run"]["evaluator"]["judge_cross_tokens"] is None
    write(tmp_path, "x.json", d)
    row = us.aggregate(us.load([tmp_path])[0], ("team",))[0]
    assert row["judge_tokens"] is None and row["tokens"] is None


def test_cross_judge_cost_unknown_makes_the_run_cost_unknown(tmp_path):
    d = _with_cross({"calls": 1, "cost": 0.0, "cost_known": False, "prompt_tokens": 1, "completion_tokens": 1})
    write(tmp_path, "x.json", d)
    rec = us.load([tmp_path])[0][0]
    assert rec["judge_cost"] is None


def test_budget_with_unknown_judge_tokens_is_unknown_not_ok(tmp_path):
    d = _with_cross({"calls": 1, "cost": 0.0, "cost_known": True})        # cross judge ran, tokens unknown
    write(tmp_path, "x.json", d)
    runs = us.load([tmp_path])[0]
    res = us.check_budgets(runs, [{"name": "b", "period": "month", "max_tokens": 10 ** 9}], us._parse_ts("2026-11-03T05:00:00Z"))
    assert res[0]["status"] == "unknown"


def test_policy_run_budget_counts_the_cross_judge():
    from arg import judge_usage as ju
    ev = {"judge_calls": 2, "judge_tokens": 40, "judge_cost_usd": 0.01, "judge_cross_calls": 1, "judge_cross_tokens": 10, "judge_cross_cost_usd": None}
    assert ju.judge_tokens(ev) == 50 and ju.judge_cost(ev) is None
    assert ju.judge_tokens({"judge_calls": 0, "judge_tokens": None, "judge_cross_calls": 1, "judge_cross_tokens": 5}) == 5
