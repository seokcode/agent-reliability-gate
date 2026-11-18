"""GitHub App(arg/github_app): 서명, JWT·설치 토큰, REST 클라이언트, 로그 마스킹, 분류, 처리 흐름. 실제 GitHub·모델을 부르지 않는다(가짜 http·llm)."""
import base64
import json

import pytest

from arg.github_app import auth, comment, logs, webhook
from arg.github_app.classify import classify
from arg.github_app.client import MARKER, GitHubClient
from arg.github_app.handler import AppSettings, Handler
from arg.github_app.store import MemoryStore

SECRET = "whsec-test"
FAKE_TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"     # 로그에 심는 가짜 토큰(36자)
FAKE_AWS = "AKIA" + "ABCDEFGHIJKLMNOP"


# ---------------------------------------------------------------- 서명·해석
def hdrs(body, event="workflow_run", delivery="d-1", secret=SECRET):
    return {"X-Hub-Signature-256": webhook.sign(secret, body), "X-GitHub-Delivery": delivery, "X-GitHub-Event": event}


def test_signature_verify_and_parse_errors():
    body = b'{"a": 1}'
    assert webhook.verify_signature(SECRET, body, webhook.sign(SECRET, body))
    assert not webhook.verify_signature(SECRET, body, webhook.sign("other", body))
    assert not webhook.verify_signature(SECRET, body, None) and not webhook.verify_signature(SECRET, body, "sha1=abc")
    assert not webhook.verify_signature(None, body, webhook.sign(SECRET, body))
    d = webhook.parse({k.lower(): v for k, v in hdrs(body).items()}, body, SECRET)
    assert d.delivery_id == "d-1" and d.event == "workflow_run" and d.payload == {"a": 1}
    for h, sec, code in ((hdrs(body, secret="x"), SECRET, 401), (hdrs(body), None, 503)):
        with pytest.raises(webhook.WebhookError) as e:
            webhook.parse(h, body, sec)
        assert e.value.status == code
    bad = b"not json"
    with pytest.raises(webhook.WebhookError) as e:
        webhook.parse(hdrs(bad), bad, SECRET)
    assert e.value.status == 400
    no_event = {"X-Hub-Signature-256": webhook.sign(SECRET, body)}
    with pytest.raises(webhook.WebhookError) as e:
        webhook.parse(no_event, body, SECRET)
    assert e.value.status == 400


# ---------------------------------------------------------------- JWT·설치 토큰
def _dec(part):
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def test_app_jwt_claims_and_token_cache():
    jwt = auth.make_app_jwt(123, lambda data: b"SIG", now=1000)
    h, p, s = jwt.split(".")
    assert _dec(h) == {"alg": "RS256", "typ": "JWT"}
    claims = _dec(p)
    assert claims["iss"] == "123" and claims["iat"] == 940 and claims["exp"] == 1540 and claims["exp"] - 1000 < 600
    calls = []

    def http(method, url, headers, data):
        calls.append((method, url, headers["Authorization"][:7]))
        return 201, {}, json.dumps({"token": "inst-token", "expires_at": "2026-11-18T12:00:00Z"}).encode()
    t = [1795000000.0]       # 2026-11-18 10:26 UTC 근처
    tp = auth.TokenProvider(1, lambda d: b"x", http, clock=lambda: t[0])
    assert tp.token(7) == "inst-token" and tp.token(7) == "inst-token" and len(calls) == 1
    assert calls[0][:2] == ("POST", "https://api.github.com/app/installations/7/access_tokens") and calls[0][2] == "Bearer "
    t[0] += 7000
    tp.token(7)
    assert len(calls) == 2


def test_token_failure_is_reported_without_body():
    tp = auth.TokenProvider(1, lambda d: b"x", lambda *a: (401, {}, b'{"message":"Bad credentials"}'))
    with pytest.raises(PermissionError) as e:
        tp.token(1)
    assert "401" in str(e.value)


def test_load_private_key_from_env_value_or_file(tmp_path):
    assert auth.load_private_key({"ARG_GITHUB_APP_PRIVATE_KEY": "A\\nB"}) == "A\nB"
    f = tmp_path / "k.pem"
    f.write_text("PEMDATA", encoding="utf-8")
    assert auth.load_private_key({"ARG_GITHUB_APP_PRIVATE_KEY_FILE": str(f)}) == "PEMDATA"
    assert auth.load_private_key({}) is None


# ---------------------------------------------------------------- 클라이언트
class FakeGH:
    """http 함수 자리에 넣는 가짜. 호출 기록을 남기고 경로별로 응답한다."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, method, url, headers, data):
        self.calls.append((method, url, dict(headers), data))
        for (m, frag), resp in self.routes.items():
            if m == method and frag in url:
                return resp(url) if callable(resp) else resp
        return 404, {}, b"{}"


def test_job_log_follows_redirect_without_sending_the_token():
    gh = FakeGH({("GET", "/actions/jobs/9/logs"): (302, {"Location": "https://blob.example/log?sig=1"}, b""),
                 ("GET", "blob.example"): (200, {}, "2026-11-17T01:02:03.4Z hello\n".encode())})
    text = GitHubClient(gh).job_log("o/r", 9, "TOKEN")
    assert "hello" in text
    api_call, blob_call = gh.calls
    assert api_call[2]["Authorization"] == "Bearer TOKEN" and "Authorization" not in blob_call[2]


def test_job_log_error_mentions_retention_and_failed_jobs_filter():
    with pytest.raises(RuntimeError) as e:
        GitHubClient(FakeGH({("GET", "/jobs/9/logs"): (410, {}, b"")})).job_log("o/r", 9, "T")
    assert "보관" in str(e.value)
    jobs = {"jobs": [{"id": 1, "conclusion": "failure"}, {"id": 2, "conclusion": "success"}, {"id": 3, "conclusion": "cancelled"},
                     {"id": 4, "conclusion": "timed_out"}]}
    gh = FakeGH({("GET", "/runs/5/jobs"): (200, {}, json.dumps(jobs).encode())})
    assert [j["id"] for j in GitHubClient(gh).failed_jobs("o/r", 5, "T")] == [1, 4]
    with pytest.raises(PermissionError):
        GitHubClient(FakeGH({("GET", "/runs/5/jobs"): (403, {}, b"{}")})).failed_jobs("o/r", 5, "T")


def test_upsert_comment_updates_marker_comment_else_creates():
    existing = [{"id": 11, "body": "다른 코멘트"}, {"id": 22, "body": MARKER + "\n이전"}]
    gh = FakeGH({("GET", "/issues/3/comments"): (200, {}, json.dumps(existing).encode()),
                 ("PATCH", "/issues/comments/22"): (200, {}, b'{"id": 22}')})
    assert GitHubClient(gh).upsert_comment("o/r", 3, "본문", "T") == 22
    assert [c[0] for c in gh.calls] == ["GET", "PATCH"]
    gh = FakeGH({("GET", "/issues/3/comments"): (200, {}, b"[]"), ("POST", "/issues/3/comments"): (201, {}, b'{"id": 33}')})
    assert GitHubClient(gh).upsert_comment("o/r", 3, "본문", "T") == 33
    gh = FakeGH({("PATCH", "/issues/comments/5"): (200, {}, b'{"id": 5}')})
    assert GitHubClient(gh).upsert_comment("o/r", 3, "본문", "T", existing_id=5) == 5 and len(gh.calls) == 1
    with pytest.raises(PermissionError):
        GitHubClient(FakeGH({("GET", "/issues/3/comments"): (200, {}, b"[]"), ("POST", "/issues/3/comments"): (403, {}, b"{}")})
                     ).upsert_comment("o/r", 3, "본문", "T")


# ---------------------------------------------------------------- 로그
def test_mask_hides_tokens_keys_passwords_and_private_keys():
    raw = (f"2026-11-17T01:02:03.4567890Z git push https://x:{FAKE_TOKEN}@github.com\n"
           f"aws key {FAKE_AWS}\nAuthorization: Bearer abcdefghijklmnop1234\npassword=hunter2hunter2\n"
           "-----BEGIN RSA PRIVATE KEY-----\nMIIEabc\n-----END RSA PRIVATE KEY-----\n\x1b[31mred\x1b[0m\nnormal line\n")  # arg: allow-secret
    out = logs.prepare(raw)
    for secret in (FAKE_TOKEN, FAKE_AWS, "abcdefghijklmnop1234", "hunter2hunter2", "MIIEabc"):
        assert secret not in out, secret
    assert "normal line" in out and "2026-11-17T" not in out and "\x1b" not in out and logs.MASK in out


def test_failure_section_windows_around_errors_and_caps():
    lines = [f"line {i}" for i in range(500)]
    lines[300] = "##[error]Process completed with exit code 1."
    out = logs.failure_section("\n".join(lines))
    assert "line 250" in out and "##[error]" in out and "line 10" not in out and "line 450" not in out
    assert len(logs.failure_section("x" * 100000)) <= logs.MAX_CHARS
    tail = logs.failure_section("\n".join(f"l{i}" for i in range(1000)))
    assert tail.splitlines()[-1] == "l999" and len(tail.splitlines()) <= logs.MAX_LINES


# ---------------------------------------------------------------- 분류
def llm_for(**by_model):
    calls = []

    def llm(model, prompt):
        calls.append(model)
        return by_model[model]
    llm.calls = calls
    return llm


def test_classify_main_only_when_no_condition_and_cross_when_high_risk():
    llm = llm_for(main="compile_error\n근거: TS2307")
    r = classify("log", llm, "main", "cross")
    assert r["label"] == "compile_error" and r["cross_label"] is None and llm.calls == ["main"] and not r["human_review_needed"]
    llm = llm_for(main="permission_denied\n403 Forbidden", cross="permission_denied\n403")
    r = classify("log", llm, "main", "cross")
    assert r["cross_reasons"] == ["high_risk"] and llm.calls == ["main", "cross"] and r["status"] == "exact" and not r["human_review_needed"]
    llm = llm_for(main="permission_denied\n403", cross="network_error\ntimeout")
    r = classify("log", llm, "main", "cross", same_provider=True)
    assert r["status"] == "disputed" and r["human_review_needed"] and r["cross_label"] == "network_error" and r["same_provider"]


def test_classify_flags_human_review_without_cross_and_for_unreadable_label():
    r = classify("log", llm_for(main="permission_denied\n403"), "main", None)
    assert r["human_review_needed"] and r["cross_reasons"] == ["high_risk"]
    r = classify("log", llm_for(main="모르겠다 어쩌구"), "main", None)
    assert r["label"] is None and r["human_review_needed"] and "format_error" in r["cross_reasons"]


# ---------------------------------------------------------------- 처리 흐름
def run_payload(conclusion="failure", fork=False, prs=True, action="completed"):
    run = {"id": 44121251122, "conclusion": conclusion, "head_sha": "abc123", "pull_requests": [{"number": 7}] if prs else [],
           "head_repository": {"full_name": "fork/r" if fork else "o/r"}}
    return {"action": action, "workflow_run": run, "repository": {"full_name": "o/r", "owner": {"login": "o"}}, "installation": {"id": 99}}


def delivery(payload, did="d-1", event="workflow_run"):
    return webhook.Delivery(did, event, payload)


class Env:
    def __init__(self, **kw):
        job_log = kw.pop("job_log", f"2026-11-17T01:02:03Z Run deploy\nHttpError: 403 Forbidden token {FAKE_TOKEN}\n##[error]Process completed with exit code 1.\n")
        routes = {("GET", "/runs/44121251122/jobs"): (200, {}, json.dumps({"jobs": [{"id": 555, "name": "deploy", "conclusion": "failure"}]}).encode()),
                  ("GET", "/jobs/555/logs"): (200, {}, job_log.encode()),
                  ("GET", "/issues/7/comments"): (200, {}, b"[]"), ("POST", "/issues/7/comments"): (201, {}, b'{"id": 4242}'),
                  ("PATCH", "/issues/comments/4242"): (200, {}, b'{"id": 4242}'),
                  ("GET", "/commits/abc123/pulls"): (200, {}, b'[{"number": 7}]')}
        self.gh = FakeGH(routes)
        self.store = MemoryStore()
        self.llm = llm_for(main="permission_denied\nHttpError: 403 Forbidden", cross="permission_denied\n403")
        self.tokens = type("T", (), {"token": staticmethod(lambda i: "inst-token")})()
        self.handler = Handler(self.store, self.tokens, GitHubClient(self.gh), self.llm,
                               kw.pop("settings", AppSettings(model="main", cross_model="cross", dashboard_base="https://arg.test")),
                               preflight_fn=kw.pop("preflight_fn", lambda roles: {"ok": True, "warnings": []}))

    def comment_calls(self):
        return [c for c in self.gh.calls if "/issues/" in c[1] and c[0] in ("POST", "PATCH")]


def test_failed_run_is_collected_masked_classified_saved_and_commented_once():
    e = Env()
    out = e.handler.handle(delivery(run_payload()))
    assert out["outcome"] == "classified" and out["pr"] == 7 and out["commented"] and out["comment_id"] == 4242
    rec = e.store.failures[(44121251122, 555)]
    assert rec["label"] == "permission_denied" and rec["status"] == "ok" and rec["repo_full_name"] == "o/r" and rec["comment_id"] == 4242
    assert rec["human_review_needed"] is False and rec["installation_id"] == 99
    body = json.loads(e.comment_calls()[0][3])["body"]
    for blob in (rec["log_masked"], body, json.dumps(rec["classification"], ensure_ascii=False)):
        assert FAKE_TOKEN not in blob
    assert "permission_denied" in body and MARKER in body and "arg.test/github/failures" in body and "코드를 실행하지 않고" in body
    assert e.store.installation(99)["account_login"] == "o"          # 설치가 자동 등록된다
    assert e.gh.calls[0][2]["Authorization"] == "Bearer inst-token"


def test_duplicate_delivery_is_processed_once_and_second_run_updates_same_comment():
    e = Env()
    assert e.handler.handle(delivery(run_payload()))["outcome"] == "classified"
    n_calls = len(e.gh.calls)
    assert e.handler.handle(delivery(run_payload()))["outcome"] == "duplicate" and len(e.gh.calls) == n_calls
    out = e.handler.handle(delivery(run_payload(), did="d-2"))
    assert out["comment_id"] == 4242 and [c[0] for c in e.comment_calls()] == ["POST", "PATCH"] and len(e.store.failures) == 1


def test_non_failure_other_events_and_no_pr_do_nothing_or_save_only():
    e = Env()
    assert e.handler.handle(delivery(run_payload(conclusion="success")))["outcome"] == "not_failed"
    assert e.handler.handle(delivery(run_payload(action="requested"), did="d-2"))["outcome"] == "not_failed"
    assert e.handler.handle(delivery({}, did="d-3", event="push"))["outcome"] == "ignored_event"
    assert e.gh.calls == [] and e.llm.calls == []
    e2 = Env()
    e2.gh.routes[("GET", "/commits/abc123/pulls")] = (200, {}, b"[]")
    out = e2.handler.handle(delivery(run_payload(prs=False)))
    assert out["outcome"] == "classified_no_pr" and e2.comment_calls() == [] and len(e2.store.failures) == 1


def test_fork_pr_is_classified_but_not_commented_by_default_and_can_be_enabled():
    e = Env()
    out = e.handler.handle(delivery(run_payload(fork=True)))
    assert out["fork"] and not out["commented"] and "D-1" in out["comment_skipped"] and e.comment_calls() == [] and len(e.store.failures) == 1
    e = Env(settings=AppSettings(model="main", cross_model="cross", fork_comment=True))
    assert e.handler.handle(delivery(run_payload(fork=True)))["commented"]


def test_model_precheck_failure_stops_classification_and_says_so_in_the_comment():
    def boom(roles):
        raise RuntimeError("모델 사전 검증에서 멈췄다.\n- cross `gpt-6-luna`: unavailable — 키가 없다")
    e = Env(preflight_fn=boom)
    out = e.handler.handle(delivery(run_payload()))
    assert out["commented"] and e.llm.calls == []                      # 분류 요청이 한 건도 나가지 않는다
    rec = e.store.failures[(44121251122, 555)]
    assert rec["status"] == "model_check_failed" and rec["label"] is None
    assert "모델 검증 실패로 분류하지 않음" in json.loads(e.comment_calls()[0][3])["body"]


def test_alias_warning_is_shown_and_human_review_marked_when_disputed():
    e = Env(preflight_fn=lambda roles: {"ok": True, "warnings": ["classify `main`: 응답 식별자가 별칭이라 실제 버전은 확인할 수 없다"]})
    e.llm = llm_for(main="permission_denied\n403", cross="network_error\nx")
    e.handler.llm = e.llm
    e.handler.handle(delivery(run_payload()))
    body = json.loads(e.comment_calls()[0][3])["body"]
    assert "경고: classify" in body and "사람 검토 필요" in body and "사람 검토 대기 1건" in body and "갈렸다" in body
    assert e.store.failures[(44121251122, 555)]["human_review_needed"] is True


def test_installation_events_register_and_suspend():
    e = Env()
    e.handler.handle(delivery({"action": "created", "installation": {"id": 5, "account": {"login": "acme"}}}, "i-1", "installation"))
    assert e.store.installation(5) == {"installation_id": 5, "account_login": "acme", "project_id": None, "suspended": False}
    e.handler.handle(delivery({"action": "suspend", "installation": {"id": 5, "account": {"login": "acme"}}}, "i-2", "installation"))
    assert e.store.installation(5)["suspended"] is True
    p = run_payload()
    p["installation"]["id"] = 5
    assert e.handler.handle(delivery(p, "d-9"))["outcome"] == "installation_suspended"


def test_comment_build_variants():
    body = comment.build([{"job_name": "j", "status": "ok", "label": None, "human_review_needed": True}], None, None, "사유")
    assert "분류하지 않았다: 사유" in body and "라벨을 읽지 못함" in body
    long = comment.build([{"job_name": "j", "status": "ok", "label": "other", "evidence": "x" * 1000, "same_provider": True}])
    assert "…" in long and "같은 제공사" in long and len(long) < 1500
