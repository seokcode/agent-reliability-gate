"""사람 검토 기록(#336) 끝에서 끝까지: 어댑터가 큐에 올림 -> `arg review confirm` -> 대기 시간 통계, DB 감사 기록."""
from __future__ import annotations

import datetime as dt
import json

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from arg import adapter, cli
from arg import human_queue as hq
from arg.db.models import AuditLog, Base, Project


def _queued_run(tmp_path):
    """어댑터를 실제로 돌려 만든 실행 결과. 고위험 범주 1건이 사람 검토 큐에 올라간다(규칙 채점은 정답)."""
    cases = tmp_path / "cases.jsonl"
    cases.write_text(json.dumps({"id": "c1", "evidence": "permission denied", "category": "permission_denied", "expected_root_cause": "permission_denied"}) + "\n", encoding="utf-8")
    cfg = {"cases_file": str(cases), "dataset_id": "t", "n_cases": 1, "model": "m", "prompt": "p", "repeats": 1,
           "temperature": 0, "max_tokens": 50, "judge_model": "none", "agent_price_registered": False, "runner": "deepeval",
           "run_id": "r1", "ref": "head", "created_at": "2026-12-01T00:00:00Z", "cases_digest": "d"}
    call = {"case_id": "c1", "rep": 1, "text": "permission_denied", "label": "permission_denied", "category": "permission_denied",
            "prompt_tokens": 100, "completion_tokens": 10, "cost_header": None, "latency_ms": 5.0,
            "judge_scores": {"correctness": {"score": 1.0, "success": True}}}
    doc = adapter.convert({"config": cfg, "calls": [call],
                           "judge_usage": {"calls": 0, "cost": 0.0, "cost_known": True, "prompt_tokens": 0, "completion_tokens": 0}})
    run = tmp_path / "run.json"
    run.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    dec = tmp_path / "decisions.json"
    dec.write_text(json.dumps({"c1": {"score": 0.0, "note": "권한 문제가 아니다"}}, ensure_ascii=False), encoding="utf-8")
    return run, dec, doc["cases"][0]["human_review"]


def _answer_after(monkeypatch, queued_at: str, **delta) -> str:
    at = (dt.datetime.fromisoformat(queued_at) + dt.timedelta(**delta)).isoformat(timespec="seconds")
    monkeypatch.setattr(cli, "_now_iso", lambda: at)
    return at


def _confirm(run, dec, *extra):
    return cli.main(["review", "confirm", "--run", str(run), "--decisions", str(dec), "--reviewer", "kim", *extra])


def _db(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'arg.db'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        s.add(Project(slug="p1", name="P1"))
        s.commit()
    monkeypatch.setenv("ARG_DATABASE_URL", url)
    return engine


def test_adapter_queue_to_confirm_to_stats_wait_time(tmp_path, monkeypatch, capsys):
    run, dec, queued = _queued_run(tmp_path)
    assert queued["status"] == "pending" and queued["cause"] == "high_risk" and queued["queued_at"]
    answered_at = _answer_after(monkeypatch, queued["queued_at"], hours=2)

    assert _confirm(run, dec) == 0
    hr = json.loads(run.read_text(encoding="utf-8"))["cases"][0]["human_review"]
    assert (hr["queued_at"], hr["answered_at"], hr["final_decision"]) == (queued["queued_at"], answered_at, "overturned")
    s = hq.review_stats([hr])
    assert s["wait_seconds"] == {"n": 1, "median": 7200.0, "p90": 7200.0}
    assert s["by_cause"] == {"high_risk": 1} and s["final"]["overturned"] == 1
    assert "감사 기록은 남기지 않았다" in capsys.readouterr().out        # --project 가 없으면 파일에만 남는다고 알린다

    assert cli.main(["review", "report", "--run", str(run)]) == 0
    assert "중앙값 2.0시간" in capsys.readouterr().out


def test_confirm_with_project_writes_audit_record(tmp_path, monkeypatch):
    engine = _db(tmp_path, monkeypatch)
    run, dec, queued = _queued_run(tmp_path)
    answered_at = _answer_after(monkeypatch, queued["queued_at"], minutes=30)

    assert _confirm(run, dec, "--project", "p1") == 0
    with Session(engine) as s:
        row = s.scalars(select(AuditLog)).one()
        assert row.project_id == s.scalars(select(Project.id)).one()
    assert (row.actor, row.action, row.target_type, row.target_id) == ("cli:kim", "review.confirm", "review", "r1:c1")
    assert row.detail == {"run_id": "r1", "case_id": "c1", "score": 0.0, "note": "권한 문제가 아니다", "cause": "high_risk",
                          "queued_at": queued["queued_at"], "answered_at": answered_at,
                          "model_score": 1.0, "final_decision": "overturned"}


@pytest.mark.parametrize("setup,message", [("no_url", "ARG_DATABASE_URL"), ("no_project", "프로젝트가 없다")])
def test_confirm_does_not_touch_file_when_audit_cannot_be_written(tmp_path, monkeypatch, capsys, setup, message):
    if setup == "no_url":
        monkeypatch.delenv("ARG_DATABASE_URL", raising=False)
    else:
        _db(tmp_path, monkeypatch)
    run, dec, _ = _queued_run(tmp_path)
    before = run.read_text(encoding="utf-8")

    assert _confirm(run, dec, "--project", "nope") == 2
    assert run.read_text(encoding="utf-8") == before        # 감사 기록 없이 확정되지 않는다
    assert message in capsys.readouterr().err
