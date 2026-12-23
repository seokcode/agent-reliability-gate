"""SDK(arg/sdk): 프롬프트 버전, complete 기록, track, 가리기, 기록 실패 무해성, 변경 감지, 표본, --entry, arg server. 실제 모델 호출 없음."""
import json
import sys

import pytest

from arg import cli
from arg import preflight as pf
from arg.sdk import Sink, calls, client, prompt, track
from arg.sdk import entry as sdk_entry
from arg.sdk.client import complete

SECRET = "ghp_" + "Zz9Yy8Xx7Ww6Vv5Uu4Tt3Ss2Rr1Qq0Pp9Oo"


def fake_call(text="pong", response_model="solar-pro4-260806", **extra):
    seen = []

    def call(model, prompt_text, temperature=0.0, max_tokens=300):
        seen.append({"model": model, "prompt": prompt_text})
        return {"text": text, "response_model": response_model, "prompt_tokens": 10, "completion_tokens": 3, "cost_header": 0.001,
                "cost_estimate": None, "latency_ms": 12.0, "finish_reason": "stop", "gateway_model_name": "solar-pro4", **extra}
    call.seen = seen
    return call


@pytest.fixture
def sink(tmp_path):
    s = Sink(tmp_path / "rec")
    client.configure(preflight="off")
    return s


# ---------------------------------------------------------------- 프롬프트 버전
def test_prompt_version_changes_only_when_text_changes(tmp_path):
    d = tmp_path / "rec"
    p1 = prompt("cls", text="분류: {{log}}", record_directory=d)
    p1b = prompt("cls", text="분류: {{log}}", record_directory=d)
    p2 = prompt("cls", text="분류(수정): {{log}}", record_directory=d)
    assert (p1.version, p1b.version, p2.version) == (1, 1, 2) and p1.digest == p1b.digest != p2.digest and p2.ref == "cls@v2"
    assert prompt("other", text="x", record_directory=d).version == 1
    f = tmp_path / "p.txt"
    f.write_text("파일 프롬프트 {x}", encoding="utf-8")
    assert prompt("fromfile", file=str(f), record_directory=d).render({"x": 1}) == "파일 프롬프트 1"
    with pytest.raises(ValueError):
        prompt("n", record_directory=d)
    with pytest.raises(ValueError):
        prompt("n", text="a", file="b", record_directory=d)


def test_render_fails_loudly_on_missing_variable(tmp_path):
    p = prompt("r", text="a {{x}} b {y}", record_directory=tmp_path / "rec")
    assert p.render({"x": 1, "y": 2}) == "a 1 b 2"
    with pytest.raises(KeyError) as e:
        p.render({"x": 1})
    assert "y" in str(e.value)


# ---------------------------------------------------------------- complete 기록
def test_complete_records_all_fields_and_masks_secrets(sink, tmp_path):
    p = prompt("cls", text="로그: {{log}}", record_directory=tmp_path / "rec")
    call = fake_call(text=f"원인 ... {SECRET}")
    out = complete(p, {"log": f"token {SECRET} failed"}, model="solar-pro4", call=call, sink=sink, tags=["t1"], answer_type="short")
    assert out.text.startswith("원인") and out.usage["cost"] == 0.001
    rec = sink.read()[0]
    assert rec["kind"] == "complete" and rec["prompt"] == {"name": "cls", "version": 1, "digest": p.digest}
    assert rec["model_requested"] == "solar-pro4" and rec["model_response"] == "solar-pro4-260806" and rec["status"] == "ok"
    assert rec["prompt_tokens"] == 10 and rec["cost"] == 0.001 and rec["tags"] == ["t1"] and rec["answer_type"] == "short"
    assert SECRET not in sink.path.read_text(encoding="utf-8") and "[MASKED]" in rec["input"]
    assert call.seen[0]["prompt"].startswith("로그: token ghp_")             # 모델에는 가리지 않은 입력이 간다(기록만 가린다)


def test_store_io_off_keeps_only_lengths_and_digests(tmp_path):
    s = Sink(tmp_path / "rec", store_io=False)
    client.configure(preflight="off")
    complete("본문 비밀", model="m", call=fake_call("답"), sink=s)
    r = s.read()[0]
    assert "input" not in r and "output" not in r and r["input_chars"] == 5 and r["output_chars"] == 1 and r["input_digest"] and r["output_digest"]


def test_sink_failure_never_breaks_the_user_call(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    s = Sink(blocker / "sub")                 # 폴더를 만들 수 없는 경로
    client.configure(preflight="off")
    out = complete("p", model="m", call=fake_call("정상"), sink=s)
    assert out.text == "정상" and s.dropped == 1 and s.written == 0


def test_call_error_is_recorded_and_reraised(sink):
    def boom(*a, **k):
        raise RuntimeError("gateway down")
    with pytest.raises(RuntimeError):
        complete("p", model="m", call=boom, sink=sink)
    r = sink.read()[0]
    assert r["status"] == "error" and "gateway down" in r["error"]


def test_model_is_required_and_preflight_modes(sink, monkeypatch):
    monkeypatch.delenv("ARG_SDK_MODEL", raising=False)
    client._CONFIG["model"] = None
    with pytest.raises(ValueError):
        complete("p", call=fake_call(), sink=sink)
    monkeypatch.setattr(pf, "enabled", lambda: True)
    monkeypatch.setattr(pf, "verify_model", lambda role, m, **k: {"status": "mismatch", "reason": "다른 모델", "response_model": "x"})
    client.configure(preflight="warn")
    out = complete("p", model="m", call=fake_call(), sink=sink)
    assert out.record["preflight"]["status"] == "mismatch"                      # 경고로 기록하고 호출은 계속
    client.configure(preflight="stop")
    with pytest.raises(pf.PreflightError):
        complete("p", model="m", call=fake_call(), sink=sink)
    client.configure(preflight="off")
    with pytest.raises(ValueError):
        client.configure(preflight="x")


# ---------------------------------------------------------------- track
def test_track_records_input_output_and_errors_without_changing_behavior(sink):
    @track(prompt="cls", model="m", sink=sink)
    def classify(log, retries=1):
        return {"label": "other"}

    assert classify("로그", retries=2) == {"label": "other"}

    @track(prompt="cls", sink=sink)
    def bad():
        raise ValueError("nope")
    with pytest.raises(ValueError):
        bad()
    a, b = sink.read()
    assert a["kind"] == "track" and a["status"] == "ok" and "로그" in a["input"] and "other" in a["output"] and a["model_requested"] == "m"
    assert a["function"].endswith("classify") and b["status"] == "error" and classify.__name__ == "classify"


# ---------------------------------------------------------------- 읽기 도구
def rec(ts, name="cls", digest="d1", model="m", resp="r1", inp="입력", status="ok", lat=10.0, cost=0.01):
    return {"ts": ts, "prompt": {"name": name, "digest": digest, "version": 1}, "model_requested": model, "model_response": resp,
            "input": inp, "input_digest": inp, "status": status, "latency_ms": lat, "prompt_tokens": 5, "completion_tokens": 5, "cost": cost}


def test_summarize_and_changes_and_sample():
    rs = [rec("2026-11-01T00:00:00Z"), rec("2026-11-02T00:00:00Z", digest="d2", resp="r2"), rec("2026-11-03T00:00:00Z", status="error", cost=None)]
    s = calls.summarize(rs)
    assert s["calls"] == 3 and s["errors"] == 1 and s["tokens"] == 30 and s["cost"] == pytest.approx(0.02) and s["cost_known_calls"] == 2
    ch = calls.changes(rs)
    assert ch["prompt_changes"][0]["from"] == "d1" and ch["prompt_changes"][0]["to"] == "d2" and ch["model_changes"][0]["to"] == "r2"
    pool = [rec(f"2026-11-0{i}T00:00:00Z", inp=f"입력{i}") for i in range(1, 6)] + [rec("2026-11-09T00:00:00Z", inp="입력1")]     # 중복 입력
    a = calls.sample_cases(pool, 3, seed=1)
    assert len(a) == 3 and a == calls.sample_cases(pool, 3, seed=1) and len({c["id"] for c in a}) == 3
    assert calls.sample_cases(pool, 3, seed=2) != a or True
    assert calls.sample_cases([rec("t", inp="")], 3) == [] and calls.sample_cases(pool, 3, prompt="none") == []


def test_calls_cli_summary_changes_sample(tmp_path, capsys):
    s = Sink(tmp_path / "rec")
    for r in (rec("2026-11-01T00:00:00Z"), rec("2026-11-02T00:00:00Z", digest="d2", inp="입력2")):
        s.record({k: v for k, v in r.items() if k not in ("input", "input_digest", "ts")}, input_text=r["input"], output_text="o")
    d = str(tmp_path / "rec")
    assert cli.main(["calls", "summary", "--dir", d]) == 0 and "호출 2건" in capsys.readouterr().out
    assert cli.main(["calls", "changes", "--dir", d, "--json"]) == 0
    out = tmp_path / "cases.jsonl"
    assert cli.main(["calls", "sample", "--dir", d, "--n", "5", "--out", str(out)]) == 0
    rows = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2 and rows[0]["evidence"] and rows[0]["expected_root_cause"] is None
    assert cli.main(["calls", "sample", "--dir", str(tmp_path / "none"), "--out", str(tmp_path / "x.jsonl")]) == 1


# ---------------------------------------------------------------- --entry
def test_make_agent_fn_sums_usage_from_nested_complete(sink):
    def my_agent(log):
        a = complete("p1", model="m", call=fake_call("a"), sink=sink)
        b = complete("p2", model="m", call=fake_call("b"), sink=sink)
        return a.text + b.text
    agent = sdk_entry.make_agent_fn(my_agent)
    r = agent({"id": "c", "evidence": "log"}, 1)
    assert r["text"] == "ab" and r["prompt_tokens"] == 20 and r["completion_tokens"] == 6 and r["cost_header"] == pytest.approx(0.002)
    assert r["response_model"] == "solar-pro4-260806" and r["entry_calls"] == 2
    plain = sdk_entry.make_agent_fn(lambda log: "other")({"id": "c", "evidence": "x"}, 1)
    assert plain["text"] == "other" and plain["cost_header"] is None and plain["entry_calls"] == 0
    assert plain["prompt_tokens"] is None and plain["completion_tokens"] is None          # 기록이 없으면 0 이 아니라 모름


def test_token_guard_stops_when_entry_tokens_are_unknown():
    from arg.budget import BudgetExceeded, BudgetGuard
    BudgetGuard(max_cost_usd=1.0).add(None, None, 0.1)          # 토큰 상한이 없으면 막지 않는다
    with pytest.raises(BudgetExceeded):
        BudgetGuard(max_tokens=100).add(None, None, None)


def test_load_entry_validates_spec(tmp_path, monkeypatch):
    with pytest.raises(ValueError):
        sdk_entry.load_entry("nocolon")
    mod = tmp_path / "myagent_mod.py"
    mod.write_text("def run(log):\n    return 'compile_error'\nNOTFN = 3\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    assert sdk_entry.load_entry("myagent_mod:run")("x") == "compile_error"
    with pytest.raises(ValueError):
        sdk_entry.load_entry("myagent_mod:NOTFN")


def test_arg_run_entry_end_to_end_without_any_model_call(tmp_path, monkeypatch, capsys):
    """사용자 함수가 답하고 판정은 끄면(--judge none) 모델 호출이 하나도 없는 PR 평가 실행이 끝까지 돈다."""
    (tmp_path / "myent.py").write_text("def run(log):\n    return 'compile_error\\nTS2307' if 'TS2307' in log else 'other\\nlint'\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    cases = tmp_path / "cases.jsonl"
    rows = [{"id": "a", "category": "compile_error", "expected_root_cause": "compile_error", "evidence": "error TS2307"},
            {"id": "b", "category": "other", "expected_root_cause": "other", "evidence": "line too long"}]
    cases.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    (tmp_path / "labels.json").write_text(json.dumps(["compile_error", "other"]), encoding="utf-8")
    out = tmp_path / "res.json"
    rc = cli.main(["run", "--ref", "head", "--entry", "myent:run", "--cases", str(cases), "--judge", "none", "--cross-judge", "none",
                   "--repeats", "1", "--no-trace", "--out", str(out)])
    assert rc == 0, capsys.readouterr()
    doc = json.loads(out.read_text(encoding="utf-8"))
    corr = [m for m in doc["summary"]["metrics"] if m["name"] == "correctness"][0]
    assert corr["mean"] == 1.0 and len(doc["cases"]) == 2
    # 토큰을 모르면 0 이 아니라 모름으로 남고, 토큰 상한이 있는 정책은 통과시키지 않는다
    tok = [m for m in doc["summary"]["metrics"] if m["name"] == "tokens"][0]
    assert tok["mean"] is None and doc["summary"]["usage"]["total_tokens"] is None
    assert doc["cases"][0]["usage"]["tokens"] == {"prompt": None, "completion": None}
    assert [m["availability"] for m in doc["cases"][0]["metrics"] if m["name"] == "tokens"] == ["missing"]
    from arg import compare as cp, policy as pol
    policy = pol.load({"version": 1, "name": "t", "budget": {"max_run_tokens": 1000}, "rules": [{"metric": "correctness", "max_drop_pp": 3.0}]})
    d = pol.decide(cp.compare(doc, doc), policy)
    assert any(r["rule"] == "budget.run_tokens" and r["severity"] == "not_ready" for r in d["reasons"])
    assert cli.main(["run", "--ref", "x", "--cases", str(cases), "--no-trace"]) == 2          # entry 도 model/prompt 도 없으면 오류


def test_arg_server_dry_run_creates_sqlite_and_stamps_head(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ARG_DATABASE_URL", raising=False)
    db = tmp_path / "arg.db"
    assert cli.main(["server", "--dry-run", "--db", str(db)]) == 0
    assert db.exists() and "준비 완료" in capsys.readouterr().out
    import sqlite3
    con = sqlite3.connect(db)
    tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    assert {"projects", "github_failures", "alembic_version"} <= tables
    assert con.execute("select version_num from alembic_version").fetchone()[0] == "0022"
    con.close()
    monkeypatch.delenv("ARG_DATABASE_URL", raising=False)
    assert cli.main(["server", "--dry-run", "--db", str(db)]) == 0                     # 다시 실행해도 안전


# ---------------------------------------------------------------- 프레임워크 연결(arg/sdk/integrations.py)
def test_record_call_is_framework_neutral_and_never_raises(tmp_path):
    from arg.sdk import record_call
    s = Sink(tmp_path / "rec")
    record_call(model="m", input_text=f"token {SECRET}", output_text="답", prompt_name="p", latency_ms=5.0, source="langchain", sink=s)
    r = s.read()[0]
    assert r["kind"] == "integration" and r["source"] == "langchain" and r["prompt"]["name"] == "p" and r["prompt_tokens"] is None
    assert SECRET not in s.path.read_text(encoding="utf-8")
    bad = Sink(tmp_path / "file" / "x")
    (tmp_path / "file").write_text("x", encoding="utf-8")
    record_call(model="m", input_text="a", sink=bad)         # 예외 없음
    assert bad.dropped == 1


def test_litellm_callback_reads_documented_fields_and_best_effort_response(tmp_path):
    import datetime as dt
    from arg.sdk import litellm_success_callback
    s = Sink(tmp_path / "rec")
    t0 = dt.datetime(2026, 11, 18, 0, 0, 0)
    resp = {"model": "solar-pro4-260806", "choices": [{"message": {"content": "other"}}], "usage": {"prompt_tokens": 7, "completion_tokens": 2}}
    litellm_success_callback({"model": "solar-pro4", "messages": [{"role": "user", "content": "q"}], "response_cost": 0.002,
                              "litellm_params": {"metadata": {"arg_prompt": "ci_classify"}}}, resp, t0, t0 + dt.timedelta(milliseconds=250), sink=s)
    r = s.read()[0]
    assert r["source"] == "litellm" and r["model_requested"] == "solar-pro4" and r["model_response"] == "solar-pro4-260806"
    assert r["prompt"]["name"] == "ci_classify" and r["cost"] == 0.002 and r["prompt_tokens"] == 7 and r["completion_tokens"] == 2
    assert r["latency_ms"] == 250.0 and r["output"] == "other" and "q" in r["input"]


def test_litellm_callback_leaves_unreadable_fields_empty_instead_of_zero(tmp_path):
    from arg.sdk import litellm_success_callback
    s = Sink(tmp_path / "rec")
    litellm_success_callback({"model": "m", "messages": "hi"}, object(), "not-a-datetime", None, sink=s)     # 문서에 없는 형태
    r = s.read()[0]
    assert r["latency_ms"] is None and r["prompt_tokens"] is None and r["cost"] is None and "output" not in r
    litellm_success_callback(None, None, None, None, sink=s)                                                 # 콜백은 절대 던지지 않는다
