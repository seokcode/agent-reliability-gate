"""scripts/gate_status.py 시험(#26): GitHub 호출은 모의(gh api 대체). 실제 GitHub 에 게시하는 동작은 PR 의 Actions 실행에서 확인한다."""
import importlib.util
import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("gate_status", ROOT / "scripts" / "gate_status.py")
gs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gs)


class FakeGh:
    def __init__(self, comments=None):
        self.calls, self.comments = [], comments or []

    def __call__(self, args, stdin=None):
        self.calls.append((args, stdin))
        if "--paginate" in args:
            return json.dumps([self.comments])
        return "{}"


def gate(tmp_path, decision, reasons=()):
    p = tmp_path / "gate.json"
    p.write_text(json.dumps({"decision": decision, "reasons": list(reasons)}), encoding="utf-8")
    return p


@pytest.mark.parametrize("decision,state", [("pass", "success"), ("warn", "success"), ("fail", "failure"), ("not_ready", "failure")])
def test_decisions_map_to_github_states(tmp_path, decision, state):
    d, desc = gs.load_gate(gate(tmp_path, decision))
    assert gs.status_payload(d, desc, "arg/gate", None)["state"] == state


def test_not_ready_state_is_configurable_and_error_cases(tmp_path):
    assert gs.status_payload("not_ready", "x", "arg/gate", None, "pending")["state"] == "pending"
    assert gs.load_gate(tmp_path / "missing.json")[0] == "error"                       # 파일 없음 → error
    bad = tmp_path / "bad.json"
    bad.write_text("not json", encoding="utf-8")
    assert gs.load_gate(bad)[0] == "error"
    unknown = gate(tmp_path, "maybe")
    assert gs.load_gate(unknown)[0] == "error" and gs.status_payload("error", "x", "arg/gate", None)["state"] == "error"


def test_description_is_truncated_to_github_limit_and_warn_counts_enforced(tmp_path):
    assert len(gs.status_payload("pass", "가" * 500, "arg/gate", "http://run")["description"]) == 140
    _, desc = gs.load_gate(gate(tmp_path, "warn", [{"severity": "warn", "enforced": True}, {"severity": "warn", "enforced": False}]))
    assert "(1건)" in desc


def test_status_is_posted_to_head_sha_with_context(tmp_path):
    fake = FakeGh()
    rc = gs.run(["--gate", str(gate(tmp_path, "fail")), "--repo", "o/r", "--sha", "abc123", "--context", "arg/gate", "--target-url", "http://run"], api=fake)
    assert rc == 0
    args, stdin = fake.calls[0]
    assert "repos/o/r/statuses/abc123" in args and "POST" in args
    body = json.loads(stdin)
    assert body["state"] == "failure" and body["context"] == "arg/gate" and body["target_url"] == "http://run"


def test_comment_is_created_once_then_updated_not_duplicated(tmp_path):
    comment = tmp_path / "c.md"
    comment.write_text("결정 요약", encoding="utf-8")
    first = FakeGh(comments=[])
    gs.run(["--gate", str(gate(tmp_path, "pass")), "--repo", "o/r", "--sha", "s", "--pr", "7", "--comment-file", str(comment)], api=first)
    post = [c for c in first.calls if "POST" in c[0] and "issues/7/comments" in c[0][-3]]
    assert post and json.loads(post[0][1])["body"].startswith(gs.MARKER)
    existing = [{"id": 99, "body": f"{gs.MARKER}\n이전", "user": {"type": "Bot"}}]
    second = FakeGh(comments=existing)
    gs.run(["--gate", str(gate(tmp_path, "pass")), "--repo", "o/r", "--sha", "s", "--pr", "7", "--comment-file", str(comment)], api=second)
    patch = [c for c in second.calls if "PATCH" in c[0]]
    assert patch and "issues/comments/99" in patch[0][0][-3]
    assert not [c for c in second.calls if "POST" in c[0] and "issues/7/comments" in c[0][-3]]      # 새 코멘트를 쌓지 않는다


def test_human_comment_with_same_marker_is_never_edited(tmp_path):
    comment = tmp_path / "c.md"
    comment.write_text("x", encoding="utf-8")
    human = [{"id": 5, "body": f"{gs.MARKER}\n사람이 쓴 글", "user": {"type": "User"}}]
    fake = FakeGh(comments=human)
    gs.run(["--gate", str(gate(tmp_path, "pass")), "--repo", "o/r", "--sha", "s", "--pr", "7", "--comment-file", str(comment)], api=fake)
    assert not [c for c in fake.calls if "PATCH" in c[0]]                                              # 봇이 아닌 코멘트는 건드리지 않고 새로 만든다
    assert [c for c in fake.calls if "POST" in c[0] and "issues/7/comments" in c[0][-3]]


def test_fork_pr_posts_nothing_and_succeeds(tmp_path, capsys):
    fake = FakeGh()
    assert gs.run(["--gate", str(gate(tmp_path, "fail")), "--repo", "o/r", "--sha", "s", "--pr", "7", "--fork"], api=fake) == 0
    assert fake.calls == [] and "fork PR" in capsys.readouterr().out


def test_permission_error_is_a_warning_by_default_and_failure_when_strict(tmp_path, capsys):
    def deny(args, stdin=None):
        raise gs.GhError("HTTP 403: Resource not accessible by integration", 403)
    g = str(gate(tmp_path, "pass"))
    assert gs.run(["--gate", g, "--repo", "o/r", "--sha", "s"], api=deny) == 0
    assert "경고" in capsys.readouterr().err
    assert gs.run(["--gate", g, "--repo", "o/r", "--sha", "s", "--strict"], api=deny) == 1


def test_script_never_prints_token_values(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GH_TOKEN", "ghs_SECRETTOKENVALUE1234567890")
    gs.run(["--gate", str(gate(tmp_path, "pass")), "--repo", "o/r", "--sha", "s"], api=FakeGh())
    out = capsys.readouterr()
    assert "SECRETTOKEN" not in out.out + out.err


def test_not_ready_state_success_is_available_for_report_only_stage_but_never_changes_fail():
    assert gs.status_payload("not_ready", "x", "arg/gate", None, "success")["state"] == "success"
    assert gs.status_payload("fail", "x", "arg/gate", None, "success")["state"] == "failure"      # 하락 위반은 이 옵션과 무관하게 failure
    assert gs.status_payload("not_ready", "x", "arg/gate", None)["state"] == "failure"            # 기본은 그대로 failure


def test_observe_mode_posts_success_and_keeps_the_real_decision_in_the_description(tmp_path):
    """#328: 관찰 모드의 fail 은 failure status 로 병합을 막으면 안 된다. 실제 결정은 설명에 남긴다."""
    p = tmp_path / "gate.json"
    p.write_text(json.dumps({"decision": "fail", "mode": "observe", "reasons": []}), encoding="utf-8")
    d, desc = gs.load_gate(p)
    payload = gs.status_payload(d, desc, "arg/gate", None)
    assert payload["state"] == "success" and "fail" in desc and "관찰 모드" in desc
    p.write_text(json.dumps({"decision": "fail", "mode": "enforce", "reasons": []}), encoding="utf-8")
    assert gs.status_payload(*gs.load_gate(p), "arg/gate", None)["state"] == "failure"
