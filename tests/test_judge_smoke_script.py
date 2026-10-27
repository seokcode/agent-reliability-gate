"""scripts/judge_smoke.py 의 모델 호출 없는 부분만 시험한다(요약 함수, 키 없음 처리). 실제 smoke 는 키·비용이 필요해 자동 시험에 넣지 않는다."""
import importlib.util
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("judge_smoke", ROOT / "scripts" / "judge_smoke.py")
js = importlib.util.module_from_spec(spec)
spec.loader.exec_module(js)


def test_requires_key_in_environment_and_never_echoes_it(monkeypatch, capsys, tmp_path):
    monkeypatch.delenv("ARG_GATEWAY_KEY", raising=False)
    assert js.main(["--base-url", "http://x", "--agent", "m", "--judges", "j", "--out-dir", str(tmp_path)]) == 2
    assert "ARG_GATEWAY_KEY" in capsys.readouterr().err


def test_summarize_reads_judge_and_metric_fields(tmp_path):
    doc = {"run": {"evaluator": {"judge_model": "solar-pro3", "judge_calls": 8, "judge_cost_status": "unknown_price"}},
           "summary": {"metrics": [{"name": "correctness", "mean": 1.0}, {"name": "evidence", "mean": 0.75, "n": 4}]},
           "cases": [{"usage": {"cost_status": "unknown_price"}}, {"usage": {}}]}
    p = tmp_path / "r.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    s = js.summarize(p)
    assert s == {"judge": "solar-pro3", "judge_calls": 8, "judge_cost_status": "unknown_price", "cases": 2, "correctness": 1.0,
                 "evidence": 0.75, "evidence_n": 4, "cost_status": {"unknown_price"}}
