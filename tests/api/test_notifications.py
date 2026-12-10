"""/v1/notifications (#323): 관리자만, 웹훅 URL 평문 비노출, SSRF 거부, outbox + 백그라운드 전송(재시도·중복 방지). 실제 웹훅 호출 없음(가짜 resolver·opener)."""
import datetime as dt
import io
import json
import logging

import pytest
from sqlalchemy import select, text

from arg import notify, secretbox
from arg.db.models import AuditLog, NotificationChannel, NotificationDelivery

from .conftest import hdr
from .test_project_decisions import decide, make_comparison, make_policy

PUBLIC = "93.184.216.34"
TOKEN = "SeCrEtToKeN1234567890"
URLS = {
    "slack": f"https://hooks.slack.com/services/T000AAAA/B000BBBB/{TOKEN}",
    "discord": f"https://discord.com/api/webhooks/112233445566/{TOKEN}",
    "google_chat": f"https://chat.googleapis.com/v1/spaces/AAAAxyz/messages?key=k-{TOKEN}&token=t-{TOKEN}",
}


class Net:
    """가짜 DNS + HTTP. calls 에는 (host, target, body) 가 쌓인다. status[host] 로 응답을 바꾸고 예외를 넣으면 던진다."""

    def __init__(self):
        self.calls, self.status, self.ip, self.reply = [], {}, PUBLIC, b"ok"

    def resolver(self, host, port, type=None):
        return [(2, 1, 6, "", (self.ip, port))]

    def opener(self, scheme, ip, port, host, method, target, headers, body, timeout):
        self.calls.append((host, target, json.loads(body)))
        s = self.status.get(host, 200)
        if isinstance(s, Exception):
            raise s
        return s, {}, self.reply

    def kw(self):
        return {"resolver": self.resolver, "opener": self.opener}


@pytest.fixture
def net(api, monkeypatch):
    monkeypatch.setenv("ARG_SECRET_KEYS", secretbox.generate_key())
    n = Net()
    api.app.state.notify_net = n.kw()
    return n


def add(api, kind="slack", name=None, events=("gate.fail", "gate.not_ready"), **kw):
    body = {"kind": kind, "name": name or kind, "url": URLS[kind], "events": list(events), **kw}
    return api.post("/v1/notifications/channels", json=body, headers=hdr("admin"))


def deliver(api, net, after=0):
    now = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=after)
    return notify.deliver_due(api.app.state.session_factory, now=now, **net.kw())


def rows(api, model=NotificationDelivery):
    with api.app.state.session_factory() as db:
        return list(db.scalars(select(model).order_by(model.created_at)))


def emit(api, key="k1", event="gate.fail"):
    with api.app.state.session_factory() as db:
        n = notify.notify(db, event, {"title": "게이트 실패", "severity": "critical", "project": "p1", "link": "https://arg.example.com/"}, dedup_key=key)
        db.commit()
        return n


def test_only_platform_admin_can_manage_channels(api, project, net):
    cid = add(api).json()["id"]
    calls = (("get", "/v1/notifications/meta"), ("get", "/v1/notifications/channels"), ("get", f"/v1/notifications/channels/{cid}/deliveries"),
             ("post", "/v1/notifications/channels"), ("patch", f"/v1/notifications/channels/{cid}"),
             ("delete", f"/v1/notifications/channels/{cid}"), ("post", f"/v1/notifications/channels/{cid}/test"))
    for method, path in calls:
        assert getattr(api, method)(path, headers=hdr("carol")).status_code == 403, path             # 프로젝트 멤버도 안 된다
        assert getattr(api, method)(path).status_code == 401, path
    valid = {"kind": "slack", "name": "x", "url": URLS["slack"], "events": ["gate.fail"]}
    assert api.post("/v1/notifications/channels", json=valid, headers=hdr("carol")).status_code == 403
    assert api.patch(f"/v1/notifications/channels/{cid}", json={"enabled": False}, headers=hdr("carol")).status_code == 403
    assert api.delete(f"/v1/notifications/channels/{cid}", headers=hdr("carol")).status_code == 403
    assert api.post(f"/v1/notifications/channels/{cid}/test", headers=hdr("carol")).status_code == 403
    meta = api.get("/v1/notifications/meta", headers=hdr("admin")).json()
    assert {k["kind"] for k in meta["kinds"]} == {"slack", "discord", "google_chat"}
    assert {e["event"] for e in meta["events"]} == {"gate.fail", "gate.not_ready"}


@pytest.mark.parametrize("kind", list(URLS))
def test_each_kind_can_be_registered_and_shows_only_a_masked_url(api, net, kind):
    r = add(api, kind)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["url_masked"].startswith("https://") and d["url_masked"].endswith("…") and TOKEN not in r.text
    assert d["enabled"] is True and d["last_delivery"] is None
    assert net.calls == []                                    # 등록은 아무것도 보내지 않는다


def test_url_never_appears_in_plaintext_in_db_api_audit_or_logs(api, project, net):
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    loggers = [logging.getLogger("arg"), logging.getLogger()]
    for lg in loggers:
        lg.addHandler(handler)
    try:
        seen = []
        r = add(api)
        cid = r.json()["id"]
        seen.append(r)
        new_url = f"https://hooks.slack.com/services/T000AAAA/B000CCCC/{TOKEN}-rotated"
        seen.append(api.patch(f"/v1/notifications/channels/{cid}", json={"url": new_url}, headers=hdr("admin")))
        net.status["hooks.slack.com"] = 404
        net.reply = f"no such hook {new_url} {TOKEN}-rotated".encode()      # 상대가 URL 을 되돌려 줘도 저장·표시하지 않는다
        seen.append(api.post(f"/v1/notifications/channels/{cid}/test", headers=hdr("admin")))
        emit(api)
        deliver(api, net)
        seen.append(api.get("/v1/notifications/channels", headers=hdr("admin")))
        seen.append(api.get(f"/v1/notifications/channels/{cid}/deliveries", headers=hdr("admin")))
        assert len(net.calls) == 2 and net.calls[0][1].endswith(f"{TOKEN}-rotated")        # 실제 전송에는 새 URL 을 쓴다
    finally:
        for lg in loggers:
            lg.removeHandler(handler)
    for resp in seen:
        assert resp.status_code < 300, resp.text
        assert TOKEN not in resp.text and "ciphertext" not in resp.text
    assert TOKEN not in stream.getvalue()
    with api.app.state.session_factory() as db:
        for table in ("notification_channels", "notification_outbox", "audit_log"):
            dump = str([tuple(row) for row in db.execute(text(f"select * from {table}"))])
            assert TOKEN not in dump, table
        actions = [a.action for a in db.scalars(select(AuditLog).where(AuditLog.action.like("notification.%")).order_by(AuditLog.created_at))]
        assert actions == ["notification.channel.create", "notification.channel.update", "notification.channel.test"]


@pytest.mark.parametrize("body", [
    {"kind": "slack", "url": URLS["slack"], "events": []},                                   # name 누락: 본문 전체가 오류에 실리면 안 된다
    {"kind": "slack", "name": "x", "url": URLS["slack"] + "a" * 3000, "events": []},
    {"kind": "slack", "name": "x", "url": [URLS["slack"]], "events": []},
    {"kind": "slack", "name": "x", "url": URLS["slack"], "events": ["nope"]},
    {"kind": "slack", "name": URLS["slack"], "url": URLS["slack"], "events": []},
])
def test_validation_errors_are_korean_and_do_not_echo_the_url(api, net, body):
    r = api.post("/v1/notifications/channels", json=body, headers=hdr("admin"))
    assert r.status_code == 422 and TOKEN not in r.text and isinstance(r.json()["detail"], str)
    assert any("가" <= ch <= "힣" for ch in r.json()["detail"])
    assert rows(api, NotificationChannel) == []


@pytest.mark.parametrize("url", [
    "http://hooks.slack.com/services/a/b/c",
    "https://evil.example.com/services/a/b/c",
    "https://hooks.slack.com.evil.example.com/services/a/b/c",
    "https://169.254.169.254/services/a/b/c",
    "https://127.0.0.1/services/a/b/c",
    "https://10.0.0.5/services/a/b/c",
    "https://user:pw@hooks.slack.com/services/a/b/c",
    "https://hooks.slack.com:8443/services/a/b/c",
    "https://hooks.slack.com/redirect?to=http://169.254.169.254/",
    "https://hooks.slack.com/services/a/b/한글",
    "https://discord.com/api/webhooks/1/x",                      # 다른 종류의 도메인
])
def test_unsafe_urls_are_rejected_on_create_and_update(api, net, url):
    r = api.post("/v1/notifications/channels", json={"kind": "slack", "name": "bad", "url": url, "events": []}, headers=hdr("admin"))
    assert r.status_code == 422, url
    cid = add(api).json()["id"]
    assert api.patch(f"/v1/notifications/channels/{cid}", json={"url": url}, headers=hdr("admin")).status_code == 422


@pytest.mark.parametrize("ip", ["10.1.2.3", "127.0.0.1", "169.254.169.254", "100.64.0.1", "::1"])
def test_allowed_domain_resolving_to_internal_address_is_rejected(api, net, ip):
    net.ip = ip
    r = add(api)
    assert r.status_code == 422 and "웹훅 URL" in r.json()["detail"]


def test_dns_rebinding_and_redirect_are_refused_at_send_time(api, net):
    cid = add(api).json()["id"]
    emit(api, "a")
    net.ip = "169.254.169.254"                                # 등록 뒤에 DNS 가 바뀌었다
    deliver(api, net)
    assert net.calls == []
    row = rows(api)[0]
    assert row.status == "pending" and row.attempts == 1 and "허용되지 않은 주소" in row.error
    net.ip = PUBLIC
    net.status["hooks.slack.com"] = 302
    deliver(api, net, after=3600)
    row = rows(api)[0]
    assert len(net.calls) == 1 and row.status == "pending" and "리다이렉트" in row.error
    last = api.get("/v1/notifications/channels", headers=hdr("admin")).json()[0]["last_delivery"]
    assert last["status"] == "error" and "리다이렉트" in last["error"] and cid


def test_gate_fail_is_queued_for_subscribers_without_sending_in_the_request(api, project, net):
    add(api, "slack")
    add(api, "discord", events=["gate.not_ready"])             # fail 은 구독하지 않는다
    add(api, "google_chat", enabled=False)
    d = decide(api, make_comparison(api), make_policy(api))
    assert d["decision"] == "fail" and net.calls == []          # 요청 경로에서는 보내지 않는다
    queued = rows(api)
    assert [(q.event, q.status, q.attempts) for q in queued] == [("gate.fail", "pending", 0)]
    assert deliver(api, net) == 1
    host, _, body = net.calls[0]
    blob = json.dumps(body, ensure_ascii=False)
    assert host == "hooks.slack.com" and "게이트 판정 실패" in blob and "프로젝트 1" in blob and "심각" in blob
    assert rows(api)[0].status == "sent" and rows(api)[0].http_status == 200


def test_gate_not_ready_is_queued(api, project, net):
    add(api)
    from .test_api import make_dataset, run_with_result
    ds = make_dataset(api)
    base = run_with_result(api, ds, "base.json", "base")
    head = run_with_result(api, ds, "base.json", "head")          # 악화 없음 + 미승인 정책 = not_ready
    cid = api.post("/v1/projects/p1/comparisons", json={"base_run_id": base, "head_run_id": head}, headers=hdr("alice")).json()["id"]
    assert decide(api, cid, make_policy(api))["decision"] == "not_ready"
    assert [q.event for q in rows(api)] == ["gate.not_ready"]


def test_repeated_same_event_is_deduplicated_within_the_cooldown(api, project, net):
    add(api)
    cid, pid = make_comparison(api), make_policy(api)
    decide(api, cid, pid)
    decide(api, cid, pid)
    assert len(rows(api)) == 1
    deliver(api, net)
    decide(api, cid, pid)                                       # 보낸 뒤에도 쿨다운 안이면 다시 보내지 않는다
    assert len(rows(api)) == 1
    with api.app.state.session_factory() as db:
        later = dt.datetime.now(dt.timezone.utc) + notify.COOLDOWN + dt.timedelta(minutes=1)
        assert notify.notify(db, "gate.fail", {"title": "t"}, dedup_key=rows(api)[0].dedup_key, now=later) == 1


def test_dead_channel_retries_with_backoff_then_delivers_and_does_not_block_others(api, net):
    add(api, "slack")
    add(api, "discord")
    net.status["hooks.slack.com"] = OSError("connection refused")
    for k in ("a", "b", "c"):
        emit(api, k)
    deliver(api, net)
    hosts = [c[0] for c in net.calls]
    assert hosts.count("discord.com") == 3                       # 정상 채널은 모두 도착
    assert hosts.count("hooks.slack.com") == 1                   # 죽은 채널은 한 번 실패하면 남은 건을 뒤로 민다
    net.calls.clear()
    assert deliver(api, net) == 0 and net.calls == []            # 백오프 전에는 다시 시도하지 않는다
    del net.status["hooks.slack.com"]                            # 복구
    deliver(api, net, after=notify.backoff_seconds(1) + 1)
    assert [c[0] for c in net.calls] == ["hooks.slack.com"] * 3
    assert {r.status for r in rows(api)} == {"sent"}


def test_backoff_grows_and_gives_up_after_max_attempts(api, net):
    assert notify.backoff_seconds(1) < notify.backoff_seconds(2) < notify.backoff_seconds(3)
    assert notify.backoff_seconds(50) == 3600
    add(api)
    net.status["hooks.slack.com"] = 500
    emit(api)
    for i in range(notify.MAX_ATTEMPTS + 3):
        deliver(api, net, after=(i + 1) * 4000)
    row = rows(api)[0]
    assert row.status == "failed" and row.attempts == notify.MAX_ATTEMPTS == len(net.calls) and row.http_status == 500


def test_test_send_is_queued_once_and_reports_the_http_result(api, net):
    cid = add(api, enabled=False).json()["id"]                    # 꺼진 채널도 시험은 할 수 있다
    net.status["hooks.slack.com"] = 404
    net.reply = b"no_service"
    r = api.post(f"/v1/notifications/channels/{cid}/test", headers=hdr("admin"))
    assert r.status_code == 202 and r.json()["status"] == "pending" and net.calls == []
    deliver(api, net)
    d = api.get(f"/v1/notifications/channels/{cid}/deliveries", headers=hdr("admin")).json()[0]
    assert d["id"] == r.json()["id"] and d["status"] == "failed" and d["http_status"] == 404 and "no_service" in d["error"] and d["attempts"] == 1


def test_disabled_channel_drops_already_queued_events(api, net):
    cid = add(api).json()["id"]
    emit(api)
    assert api.patch(f"/v1/notifications/channels/{cid}", json={"enabled": False}, headers=hdr("admin")).status_code == 200
    deliver(api, net)
    assert net.calls == [] and rows(api)[0].status == "cancelled"


def test_update_and_delete(api, net):
    cid = add(api).json()["id"]
    assert add(api).status_code == 422                            # 같은 이름
    r = api.patch(f"/v1/notifications/channels/{cid}", json={"name": "ops", "events": ["gate.fail"]}, headers=hdr("admin"))
    assert r.status_code == 200 and r.json()["name"] == "ops" and r.json()["events"] == ["gate.fail"]
    emit(api)
    assert api.delete(f"/v1/notifications/channels/{cid}", headers=hdr("admin")).status_code == 200
    assert rows(api) == [] and rows(api, NotificationChannel) == []
    assert api.delete(f"/v1/notifications/channels/{cid}", headers=hdr("admin")).status_code == 404
    assert api.get("/v1/notifications/channels/not-a-uuid/deliveries", headers=hdr("admin")).status_code == 404


def test_missing_master_key_refuses_to_store(api, net, monkeypatch):
    monkeypatch.delenv("ARG_SECRET_KEYS")
    r = add(api)
    assert r.status_code == 422 and "ARG_SECRET_KEYS" in r.json()["detail"] and rows(api, NotificationChannel) == []


@pytest.mark.parametrize("kind,key", [("slack", "blocks"), ("discord", "embeds"), ("google_chat", "cardsV2")])
def test_message_format_per_kind(kind, key):
    body = notify.format_message(kind, {"title": "게이트 실패 <!channel> @everyone", "severity": "critical", "project": "<b>p</b>",
                                        "link": "https://arg.example.com/", "at": "2026-12-10T00:00:00+00:00"})
    blob = json.dumps(body, ensure_ascii=False)
    assert key in body and "심각" in blob and "https://arg.example.com/" in blob and "2026-12-10" in blob
    if kind == "slack":
        assert "<!channel>" not in blob
    if kind == "discord":
        assert body["allowed_mentions"] == {"parse": []}
    if kind == "google_chat":
        assert "<b>p</b>" not in blob


def test_worker_thread_sends_when_woken(tmp_path, monkeypatch):
    """백그라운드 스레드가 outbox 를 실제로 비우는지(파일 SQLite: 스레드마다 다른 연결)."""
    import time

    from sqlalchemy import create_engine

    from arg.db.models import Base
    from arg.db.session import make_session_factory

    monkeypatch.setenv("ARG_SECRET_KEYS", secretbox.generate_key())
    eng = create_engine(f"sqlite:///{tmp_path / 'n.db'}")
    Base.metadata.create_all(eng)
    sf, net = make_session_factory(eng), Net()
    with sf() as db:
        notify.create_channel(db, "root", kind="slack", name="s", url=URLS["slack"], events=["gate.fail"], resolver=net.resolver)
        notify.notify(db, "gate.fail", {"title": "t"})
        db.commit()
    w = notify.Worker(sf, net=net.kw(), interval=30)
    w.start()
    try:
        w.wake()
        deadline = time.time() + 5
        while time.time() < deadline and not net.calls:
            time.sleep(0.02)
    finally:
        w.stop()
        eng.dispose()
    assert len(net.calls) == 1
