"""`arg setup`(arg/setup_cmd.py): 추천, 계획만 출력(파일 안 씀), .env 병합·백업·ARG_ 이름만, 키 값 비출력, 연결 점검(가짜 서버), 대화형(입력 주입).
모델 호출·네트워크 호출 없음(가짜 로컬 서버만 쓴다)."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import pathlib
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from arg import cli, judges, setup_cmd

FAKE_PROVIDER_KEY = "sk-FAKE-PROVIDER-KEY-0123456789"
FAKE_GATEWAY_KEY = "gw-FAKE-GATEWAY-KEY-9876543210"


def ns(**kw):
    base = dict(providers=None, main=None, cross=None, gateway_url=None, env_file=None, print_plan=False, write=False,
                print_gateway_config=False, check=False, interactive=False, write_keys=False, gateway_env=None)
    base.update(kw)
    return argparse.Namespace(**base)


def run_capture(a, **kw):
    buf = io.StringIO()
    kw.setdefault("isatty", False)
    rc = setup_cmd.run(a, out=lambda s="": buf.write(str(s) + "\n"), **kw)
    return rc, buf.getvalue()


# ------------------------------------------------------------------ 추천
def test_metrics_match_validation_notes():
    for m, d in setup_cmd.METRICS.items():
        assert f"{d['acc']}%" in judges.VALIDATION_NOTES[m], m


def test_recommend_single_provider_same_provider_cheap_cross():
    r = setup_cmd.recommend(["upstage"])
    assert (r["main"], r["cross"]) == ("solar-pro4", "solar-mini4")
    # 기본 구성(luna)이 아니라 같은 제공사 조합이므로 독립성·성능 경고를 함께 준다
    assert r["same_provider"] is True and any("같은 제공사" in w for w in r["warnings"])
    assert any("gpt-6-luna" in w and "49.3" in w for w in r["warnings"])


def test_recommend_prefers_other_provider_for_cross():
    r = setup_cmd.recommend(["upstage", "openai"])
    assert r["main"] == "solar-pro4" and r["cross"] == "gpt-6-luna" and r["same_provider"] is False
    r2 = setup_cmd.recommend(["upstage", "anthropic"])
    assert r2["cross"] == "claude-haiku-5-5"
    assert any("max_tokens" in w for w in r2["warnings"])      # haiku 출력 상한 주의


def test_recommend_openai_only_skips_worst_model_and_warns_same_provider():
    r = setup_cmd.recommend(["openai"])
    assert r["main"] == "gpt-6-luna" and r["cross"] == "gpt-5.4-nano"
    assert "gpt-5-nano" not in (r["main"], r["cross"])
    assert any("gpt-5-nano" in x for x in r["reasons"])
    assert any("같은 제공사" in w for w in r["warnings"])


def test_recommend_single_model_provider_turns_cross_off():
    r = setup_cmd.recommend(["anthropic"])
    assert r["main"] == "claude-haiku-5-5" and r["cross"] == "none"
    assert any("교차 판정을 끄는" in w for w in r["warnings"])


def test_recommend_respects_user_choice_and_warns_unvalidated():
    r = setup_cmd.recommend(["upstage"], main="my-llm", cross="solar-mini4")
    assert r["main"] == "my-llm"
    assert any("검증 이력 없음" in w for w in r["warnings"])    # 막지 않고 경고만


def test_recommend_unknown_provider_falls_back_with_warning():
    r = setup_cmd.recommend(["google"])
    assert r["main"] == judges.DEFAULT_MAIN and any("검증한 모델이 없어" in w for w in r["warnings"])


# ------------------------------------------------------------------ 게이트웨이 설정 조각
def test_gateway_config_has_no_key_values_and_uses_env_reference():
    txt = setup_cmd.gateway_config(["solar-pro4", "gpt-6-luna", "none"])
    assert "os.environ/UPSTAGE_API_KEY" in txt and "os.environ/OPENAI_API_KEY" in txt
    assert "api_base: https://api.upstage.ai/v1" in txt
    assert "input_cost_per_token" in txt and "확인 필요" in txt
    assert "sk-" not in txt


def test_key_status_never_returns_values():
    st = setup_cmd.key_status(["OPENAI_API_KEY", "UPSTAGE_API_KEY"], {"OPENAI_API_KEY": FAKE_PROVIDER_KEY})
    assert st["UPSTAGE_API_KEY"] == "없음" and FAKE_PROVIDER_KEY not in json.dumps(st, ensure_ascii=False)
    assert st["OPENAI_API_KEY"].startswith("설정됨")


# ------------------------------------------------------------------ 계획만 출력 / .env 쓰기
def test_default_prints_plan_and_writes_nothing(tmp_path):
    env = tmp_path / ".env"
    rc, out = run_capture(ns(providers="upstage,openai", env_file=str(env)), env={"OPENAI_API_KEY": FAKE_PROVIDER_KEY, "ARG_GATEWAY_KEY": FAKE_GATEWAY_KEY})
    assert rc == 0 and not env.exists() and not list(tmp_path.iterdir())
    assert "계획만 출력" in out
    assert FAKE_PROVIDER_KEY not in out and FAKE_GATEWAY_KEY not in out      # 키 값 비출력


def test_write_merges_backs_up_and_keeps_other_lines(tmp_path):
    env = tmp_path / ".env"
    original = "# 내 설정\nOTHER=1\nARG_GATEWAY_URL=http://old:4000\n\nUPSTAGE_API_KEY=keep-me\nARG_JUDGE=old-model\n"
    env.write_text(original, encoding="utf-8")
    rc, out = run_capture(ns(providers="upstage,openai", env_file=str(env), write=True, gateway_url="http://gw:4000"),
                          env={"ARG_GATEWAY_KEY": FAKE_GATEWAY_KEY, "OPENAI_API_KEY": FAKE_PROVIDER_KEY})
    assert rc == 0
    text = env.read_text(encoding="utf-8")
    assert "# 내 설정" in text and "OTHER=1" in text and "UPSTAGE_API_KEY=keep-me" in text      # 다른 줄 보존
    assert "ARG_GATEWAY_URL=http://gw:4000" in text and "http://old:4000" not in text
    assert "ARG_JUDGE=solar-pro4" in text and "ARG_CROSS_JUDGE=gpt-6-luna" in text and "old-model" not in text
    assert f"ARG_GATEWAY_KEY={FAKE_GATEWAY_KEY}" in text
    assert FAKE_PROVIDER_KEY not in text                  # 제공사 키는 ARG .env 에 쓰지 않는다
    bak = tmp_path / ".env.bak"
    assert bak.read_text(encoding="utf-8") == original      # 백업
    assert FAKE_GATEWAY_KEY not in out and FAKE_PROVIDER_KEY not in out and "keep-me" not in out
    # 두 번째 쓰기는 이전 백업을 덮어쓰지 않는다
    run_capture(ns(providers="upstage", env_file=str(env), write=True), env={})
    assert bak.read_text(encoding="utf-8") == original and (tmp_path / ".env.bak.2").exists()


def test_merge_env_only_arg_names():
    with pytest.raises(ValueError):
        setup_cmd.merge_env_text("", {"OPENAI_API_KEY": "x"})
    assert setup_cmd.merge_env_text("A=1", {"ARG_JUDGE": "m"}).splitlines() == ["A=1", "ARG_JUDGE=m"]
    # 같은 키 중복 줄은 하나로
    assert setup_cmd.merge_env_text("ARG_JUDGE=a\nARG_JUDGE=b\n", {"ARG_JUDGE": "m"}) == "ARG_JUDGE=m\n"


def test_gateway_key_not_written_when_env_missing(tmp_path):
    env = tmp_path / ".env"
    run_capture(ns(providers="upstage", env_file=str(env), write=True), env={})
    assert "ARG_GATEWAY_KEY" not in env.read_text(encoding="utf-8")


# ------------------------------------------------------------------ --write-keys (홈 안 경로만)
def test_write_keys_refuses_outside_home(tmp_path, monkeypatch):
    monkeypatch.setattr(pathlib.Path, "home", classmethod(lambda cls: tmp_path / "fakehome"))
    with pytest.raises(ValueError):
        setup_cmd.write_gateway_keys(tmp_path / "gw.env", ["OPENAI_API_KEY"], {"OPENAI_API_KEY": FAKE_PROVIDER_KEY})


def test_write_keys_inside_home_writes_values_but_never_prints(tmp_path, monkeypatch):
    monkeypatch.setattr(pathlib.Path, "home", classmethod(lambda cls: tmp_path))
    p = tmp_path / "gw.env"
    p.write_text("KEEP=1\nOPENAI_API_KEY=old\n", encoding="utf-8")
    rc, out = run_capture(ns(providers="upstage,openai", write_keys=True, gateway_env=str(p), env_file=str(tmp_path / ".env")),
                          env={"OPENAI_API_KEY": FAKE_PROVIDER_KEY})
    assert rc == 0
    text = p.read_text(encoding="utf-8")
    assert "KEEP=1" in text and f"OPENAI_API_KEY={FAKE_PROVIDER_KEY}" in text and "old" not in text
    assert (tmp_path / "gw.env.bak").exists()
    assert FAKE_PROVIDER_KEY not in out and "UPSTAGE_API_KEY" in out      # 없는 키는 건너뜀을 알린다
    rc2, out2 = run_capture(ns(providers="upstage", write_keys=True, env_file=str(tmp_path / ".env")), env={})
    assert rc2 == 2                                                   # --gateway-env 없이는 거부


# ------------------------------------------------------------------ 연결 점검(가짜 게이트웨이)
class Gw(BaseHTTPRequestHandler):
    models = ["solar-pro4", "gpt-6-luna"]
    models_status = 200
    seen_paths: list = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        Gw.seen_paths.append(self.path)
        if self.path == "/health/liveliness":
            self._send(200, b'"I\'m alive!"')
        elif self.path == "/v1/models":
            if Gw.models_status != 200:
                self._send(Gw.models_status, b"{}")
            else:
                self._send(200, json.dumps({"data": [{"id": m} for m in Gw.models]}).encode())
        else:
            self._send(404, b"{}")

    def do_POST(self):          # 모델 호출(chat completions)은 절대 오면 안 된다
        Gw.seen_paths.append("POST " + self.path)
        self._send(500, b"{}")

    def _send(self, code, body):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def gateway():
    Gw.models, Gw.models_status, Gw.seen_paths = ["solar-pro4", "gpt-6-luna"], 200, []
    srv = HTTPServer(("127.0.0.1", 0), Gw)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_check_ok_without_model_calls(gateway):
    r = setup_cmd.check_gateway(gateway, FAKE_GATEWAY_KEY, ["solar-pro4", "gpt-6-luna"])
    assert r["reachable"] and r["models_listed"] == 2 and r["missing_models"] == [] and r["errors"] == []
    assert not any(p.startswith("POST") for p in Gw.seen_paths)          # 모델 호출·토큰 소비 없음
    assert FAKE_GATEWAY_KEY not in json.dumps(r)


def test_check_reports_missing_model_and_returns_1(gateway):
    Gw.models = ["solar-pro4"]
    rc, out = run_capture(ns(providers="upstage,openai", check=True, gateway_url=gateway), env={"ARG_GATEWAY_KEY": FAKE_GATEWAY_KEY})
    assert rc == 1 and "gpt-6-luna" in out and "목록에 없는 모델" in out and FAKE_GATEWAY_KEY not in out


def test_check_unreachable_does_not_raise():
    r = setup_cmd.check_gateway("http://127.0.0.1:1", FAKE_GATEWAY_KEY, ["solar-pro4"], timeout=1)
    assert r["reachable"] is False and r["errors"] and FAKE_GATEWAY_KEY not in json.dumps(r)


def test_check_models_401_hints_key(gateway):
    Gw.models_status = 401
    r = setup_cmd.check_gateway(gateway, "wrong", ["solar-pro4"])
    assert r["reachable"] and any("키" in e for e in r["errors"])


# ------------------------------------------------------------------ 대화형(입력 주입)
def test_interactive_with_injected_input_writes_after_confirm(tmp_path):
    answers = iter(["1,2", "http://gw:4000", "y"])
    env = tmp_path / ".env"
    buf = io.StringIO()
    rc = setup_cmd.run(ns(env_file=str(env)), ask=lambda prompt="": next(answers), getpass_fn=lambda prompt="": FAKE_GATEWAY_KEY,
                       isatty=True, out=lambda s="": buf.write(str(s) + "\n"), env={})
    assert rc == 0
    t = env.read_text(encoding="utf-8")
    assert "ARG_GATEWAY_URL=http://gw:4000" in t and f"ARG_GATEWAY_KEY={FAKE_GATEWAY_KEY}" in t
    assert FAKE_GATEWAY_KEY not in buf.getvalue()


def test_interactive_decline_writes_nothing(tmp_path):
    answers = iter(["upstage", "", "n"])
    env = tmp_path / ".env"
    rc = setup_cmd.run(ns(env_file=str(env)), ask=lambda prompt="": next(answers), getpass_fn=lambda prompt="": "",
                       isatty=True, out=lambda s="": None, env={})
    assert rc == 0 and not env.exists()


def test_interactive_without_tty_is_refused(capsys):
    rc = setup_cmd.run(ns(interactive=True), isatty=False, out=lambda s="": None, env={})
    assert rc == 2 and "TTY" in capsys.readouterr().err


# ------------------------------------------------------------------ CLI 연결
def test_cli_setup_subcommand_default_is_read_only(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rc = cli.main(["setup", "--providers", "upstage", "--env-file", str(tmp_path / ".env")])
    out = capsys.readouterr().out
    assert rc in (0, None) and "ARG 설정 계획" in out and not (tmp_path / ".env").exists()


def test_cli_run_defaults_follow_env(monkeypatch, capsys):
    monkeypatch.setenv("ARG_JUDGE", "gpt-6-luna")
    monkeypatch.setenv("ARG_CROSS_JUDGE", "solar-mini4")
    with contextlib.suppress(SystemExit):
        cli.main(["run", "--help"])
    out = capsys.readouterr().out
    assert "기본 gpt-6-luna" in out


def test_recommend_validated_model_first_luna_when_openai_selected():
    # 검증된 모델 우선: openai 를 고르면 교차는 gpt-6-luna, haiku(분류 정확도가 더 높음)가 아니라 교차 역할 측정으로 고른다
    r = setup_cmd.recommend(["upstage", "openai", "anthropic"])
    assert (r["main"], r["cross"]) == ("solar-pro4", "gpt-6-luna")
    assert any("검증된 모델 우선" in x and "gpt-6-luna" in x for x in r["reasons"])
    assert not any("성능이 낮다" in w for w in r["warnings"])


def test_recommend_without_openai_warns_lower_cross_performance():
    r = setup_cmd.recommend(["upstage", "anthropic"])
    assert r["cross"] == "claude-haiku-5-5"
    assert any("gpt-6-luna" in w and "성능이 낮다" in w and "36.5" in w for w in r["warnings"])


def test_cross_role_table_matches_judges_notes():
    for m, d in setup_cmd.CROSS_ROLE.items():
        note = judges.CROSS_ROLE_NOTES[m]
        assert f"{d['catch']}%" in note and f"{d['prec']}%" in note and f"{d['common']}%" in note, m
