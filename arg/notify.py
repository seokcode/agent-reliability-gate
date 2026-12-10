"""Webhook notifications (#323): channels, the single `notify(event, payload)` entry point, the outbox and its delivery worker.

- The webhook URL is a secret. It is stored encrypted (arg/secretbox.py) and decrypted only at send time. API responses, logs,
  audit records and outbox rows carry at most the masked prefix and a fingerprint.
- Every request leaves through arg/netguard.py (https only, per-kind domain allow-list, internal addresses refused, checked again
  on each send, redirects not followed).
- `notify()` only inserts outbox rows, in the caller's transaction. Nothing is sent in the request path; `Worker` sends later
  with exponential backoff. Delivery is at-least-once.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import logging
import threading
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlsplit

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from . import netguard, secretbox
from .db.models import NotificationChannel, NotificationDelivery


@dataclass(frozen=True)
class Kind:
    label: str
    hosts: tuple[str, ...]
    path_prefix: str


KINDS = {
    "slack": Kind("Slack", ("hooks.slack.com",), "/services/"),
    "discord": Kind("Discord", ("discord.com", "discordapp.com"), "/api/webhooks/"),
    "google_chat": Kind("Google Chat", ("chat.googleapis.com",), "/v1/spaces/"),
}
# Subscribable events. Add a row here when a new call site starts calling notify().
EVENTS = {"gate.fail": "게이트 판정 실패", "gate.not_ready": "게이트 판정 불가(승인 필요)"}
TEST_EVENT = "test"
SEVERITY = {"critical": ("심각", 0xD9534F), "warning": ("주의", 0xE8A200), "info": ("정보", 0x4BACC6)}

COOLDOWN = dt.timedelta(hours=1)       # same dedup_key on the same channel is queued once per window
MAX_ATTEMPTS = 10                      # with the backoff below this spans about three hours
LEASE = dt.timedelta(minutes=2)        # a claimed row is retried after this if the process dies mid-send
TIMEOUT = 10.0
MAX_URL = 2000

_log = logging.getLogger("arg.notify")


class NotifyError(ValueError):
    """Korean message that can be shown to the user as is. Never contains the webhook URL."""


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _iso(t: dt.datetime | None) -> str | None:
    if t is None:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)).isoformat()


def backoff_seconds(attempts: int) -> int:
    return min(30 * 2 ** min(max(attempts, 1) - 1, 10), 3600)


# ----------------------------------------------------------------------------- channels
def _kind(kind: str) -> Kind:
    if kind not in KINDS:
        raise NotifyError(f"알 수 없는 채널 종류다(가능: {', '.join(KINDS)})")
    return KINDS[kind]


def check_url(kind: str, url: str, resolver=None) -> tuple[str, str]:
    """Return (url, masked url) or raise NotifyError."""
    k = _kind(kind)
    url = (url or "").strip()
    if not url:
        raise NotifyError("웹훅 URL 을 입력한다")
    if len(url) > MAX_URL or not url.isascii() or not url.isprintable() or " " in url:
        raise NotifyError(f"웹훅 URL 형식이 올바르지 않다(공백·한글 없이 {MAX_URL}자 이하)")
    try:
        v = netguard.validate_url(url, k.hosts, **({"resolver": resolver} if resolver else {}))
    except netguard.UnsafeUrl as e:
        raise NotifyError(f"웹훅 URL 을 쓸 수 없다: {e}") from None
    except ValueError:
        raise NotifyError("웹훅 URL 형식이 올바르지 않다") from None
    if v["port"] != 443:
        raise NotifyError("웹훅 URL 은 기본 https 포트(443)만 쓸 수 있다")
    if not v["target"].startswith(k.path_prefix) or len(v["target"]) <= len(k.path_prefix):
        raise NotifyError(f"{k.label} 웹훅 URL 은 https://{k.hosts[0]}{k.path_prefix} 로 시작해야 한다")
    # Only the fixed per-kind prefix is shown: everything after it may be a credential.
    return url, f"https://{v['host']}{k.path_prefix}…"


def _name(db: Session, name: str, current=None) -> str:
    name = (name or "").strip()
    if not name or len(name) > 80:
        raise NotifyError("이름은 1~80자여야 한다")
    if "://" in name:
        raise NotifyError("이름에 URL 을 넣을 수 없다")
    q = select(NotificationChannel.id).where(NotificationChannel.name == name)
    if current is not None:
        q = q.where(NotificationChannel.id != current)
    if db.scalar(q) is not None:
        raise NotifyError("같은 이름의 채널이 이미 있다")
    return name


def _events(events: list[str]) -> list[str]:
    if any(e not in EVENTS for e in events):
        raise NotifyError(f"알 수 없는 이벤트가 있다(가능: {', '.join(EVENTS)})")
    return [e for e in EVENTS if e in events]


def _secret_fields(kind: str, url: str, resolver=None) -> dict:
    url, masked = check_url(kind, url, resolver)
    try:
        ciphertext = secretbox.encrypt(url)
    except secretbox.SecretBoxError as e:
        raise NotifyError(str(e)) from None
    return {"secret_ciphertext": ciphertext, "url_masked": masked, "url_fingerprint": secretbox.fingerprint(url)}


def create_channel(db: Session, actor: str, *, kind: str, name: str, url: str, events: list[str], enabled: bool = True,
                   resolver=None) -> NotificationChannel:
    _kind(kind)
    ch = NotificationChannel(kind=kind, name=_name(db, name), events=_events(events), enabled=enabled, created_by=actor,
                             **_secret_fields(kind, url, resolver))
    db.add(ch)
    db.flush()
    return ch


def update_channel(db: Session, ch: NotificationChannel, *, name=None, url=None, events=None, enabled=None, resolver=None) -> list[str]:
    """Return the names of changed fields (for the audit log)."""
    changed: list[str] = []
    if name is not None and name.strip() != ch.name:
        ch.name = _name(db, name, ch.id)
        changed.append("name")
    if url is not None:
        for key, value in _secret_fields(ch.kind, url, resolver).items():
            setattr(ch, key, value)
        ch.last_delivery_status = ch.last_delivery_http = ch.last_delivery_error = ch.last_delivery_at = None
        changed.append("url")
    if events is not None and _events(events) != ch.events:
        ch.events = _events(events)
        changed.append("events")
    if enabled is not None and enabled != ch.enabled:
        ch.enabled = enabled
        changed.append("enabled")
    db.flush()
    return changed


def delete_channel(db: Session, ch: NotificationChannel) -> None:
    db.execute(delete(NotificationDelivery).where(NotificationDelivery.channel_id == ch.id))
    db.delete(ch)
    db.flush()


def public(ch: NotificationChannel) -> dict:
    last = None
    if ch.last_delivery_status:
        last = {"status": ch.last_delivery_status, "http_status": ch.last_delivery_http, "error": ch.last_delivery_error,
                "at": _iso(ch.last_delivery_at)}
    return {"id": str(ch.id), "kind": ch.kind, "name": ch.name, "url_masked": ch.url_masked, "url_fingerprint": ch.url_fingerprint,
            "enabled": ch.enabled, "events": list(ch.events or []), "last_delivery": last}


def delivery_public(row: NotificationDelivery) -> dict:
    return {"id": str(row.id), "event": row.event, "status": row.status, "attempts": row.attempts, "http_status": row.http_status,
            "error": row.error, "created_at": _iso(row.created_at), "sent_at": _iso(row.sent_at),
            "next_attempt_at": _iso(row.next_attempt_at) if row.status == "pending" else None}


# ----------------------------------------------------------------------------- events
def notify(db: Session, event: str, payload: dict, dedup_key: str | None = None, now: dt.datetime | None = None) -> int:
    """Queue `event` for every enabled channel subscribed to it and return how many rows were queued. Does not commit.

    payload: title, severity (critical|warning|info), project, link (dashboard URL or None). Never put secrets, prompts or
    model responses in it: it is sent to a third party.
    """
    if event not in EVENTS:
        raise ValueError(f"unknown notification event: {event}")
    now = now or _now()
    queued = 0
    for ch in db.scalars(select(NotificationChannel).where(NotificationChannel.enabled.is_(True))):
        if event not in (ch.events or []):
            continue
        if dedup_key and db.scalar(select(NotificationDelivery.id).where(
                NotificationDelivery.channel_id == ch.id, NotificationDelivery.dedup_key == dedup_key,
                NotificationDelivery.status.in_(("pending", "sent")), NotificationDelivery.created_at > now - COOLDOWN).limit(1)):
            continue
        db.add(NotificationDelivery(channel_id=ch.id, event=event, dedup_key=dedup_key, payload={"at": now.isoformat(), **payload},
                                    next_attempt_at=now, created_at=now))
        queued += 1
    db.flush()
    return queued


def queue_test(db: Session, ch: NotificationChannel) -> NotificationDelivery:
    now = _now()
    row = NotificationDelivery(channel_id=ch.id, event=TEST_EVENT, next_attempt_at=now, created_at=now,
                               payload={"title": "ARG 테스트 알림", "severity": "info", "project": None, "link": None, "at": now.isoformat()})
    db.add(row)
    db.flush()
    return row


# ----------------------------------------------------------------------------- message formats
def format_message(kind: str, payload: dict) -> dict:
    title = str(payload.get("title") or "ARG 알림")[:200]
    severity, color = SEVERITY.get(payload.get("severity"), SEVERITY["info"])
    link = payload.get("link")
    at = payload.get("at")
    when = dt.datetime.fromisoformat(at).astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if at else "-"
    fields = [("심각도", severity), ("프로젝트", str(payload.get("project") or "-")[:300]), ("시각", when)]
    if kind == "slack":
        def esc(s: str) -> str:      # stops <!channel>-style control sequences from user-chosen names
            return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        lines = [f"*{esc(title)}*", *(f"{k}: {esc(v)}" for k, v in fields), *([f"<{link}|대시보드 열기>"] if link else [])]
        return {"text": esc(f"[{severity}] {title}"), "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(lines)}}]}
    if kind == "discord":
        embed = {"title": title, "color": color, "fields": [{"name": k, "value": v, "inline": True} for k, v in fields]}
        if at:
            embed["timestamp"] = at
        if link:
            embed.update(url=link, description=f"[대시보드 열기]({link})")
        return {"embeds": [embed], "allowed_mentions": {"parse": []}}
    if kind == "google_chat":
        widgets: list[dict] = [{"textParagraph": {"text": "<br>".join(html.escape(f"{k}: {v}") for k, v in fields)}}]
        if link:
            widgets.append({"buttonList": {"buttons": [{"text": "대시보드 열기", "onClick": {"openLink": {"url": link}}}]}})
        return {"cardsV2": [{"cardId": "arg-notification",
                             "card": {"header": {"title": title, "subtitle": f"심각도: {severity}"}, "sections": [{"widgets": widgets}]}}]}
    raise ValueError(f"unknown channel kind: {kind}")


# ----------------------------------------------------------------------------- delivery
def _scrub(text: str, url: str) -> str:
    """Remove the URL and each of its credential-looking parts from a receiver's reply."""
    sp = urlsplit(url)
    parts = [url, sp.query, sp.path, *(s for s in sp.path.split("/") if len(s) >= 6), *(v for _, v in parse_qsl(sp.query) if len(v) >= 6)]
    for part in sorted(filter(None, parts), key=len, reverse=True):
        text = text.replace(part, "…")
    return text


def _send(kind: str, ciphertext: str, payload: dict, resolver=None, opener=None) -> tuple[int | None, str | None]:
    """One HTTP attempt. Returns (http status, error); error is None on 2xx."""
    try:
        url = secretbox.decrypt(ciphertext)
        kw = {"allow_hosts": _kind(kind).hosts, "timeout": TIMEOUT}
        if resolver:
            kw["resolver"] = resolver
        if opener:
            kw["opener"] = opener
        body = json.dumps(format_message(kind, payload), ensure_ascii=False).encode("utf-8")
        status, _, reply = netguard.safe_request("POST", url, {"Content-Type": "application/json; charset=utf-8"}, body, **kw)
    except (netguard.UnsafeUrl, secretbox.SecretBoxError, NotifyError) as e:
        return None, str(e)
    except Exception as e:      # exception text may quote the URL, so only the type is kept
        return None, f"전송 중 오류가 났다: {type(e).__name__}"
    if 200 <= status < 300:
        return status, None
    reason = " ".join(_scrub(reply.decode("utf-8", "replace"), url).split())[:200]
    return status, f"HTTP {status}" + (f": {reason}" if reason else "")


def _record(db: Session, row: NotificationDelivery, status: int | None, error: str | None, now: dt.datetime) -> None:
    row.attempts += 1
    row.http_status = status
    row.error = error[:300] if error else None
    if error is None:
        row.status, row.sent_at = "sent", now
    else:
        retry_at = now + dt.timedelta(seconds=backoff_seconds(row.attempts))
        if row.event == TEST_EVENT or row.attempts >= MAX_ATTEMPTS:      # the user is watching a test: report it, no retry
            row.status = "failed"
        else:
            row.next_attempt_at = retry_at
        if row.event != TEST_EVENT:
            # Push the rest of this channel's backlog back too, so a dead receiver costs one timeout per window, not one per row.
            db.execute(update(NotificationDelivery).where(
                NotificationDelivery.channel_id == row.channel_id, NotificationDelivery.id != row.id,
                NotificationDelivery.status == "pending", NotificationDelivery.event != TEST_EVENT,
                NotificationDelivery.next_attempt_at < retry_at).values(next_attempt_at=retry_at).execution_options(synchronize_session=False))
    ch = db.get(NotificationChannel, row.channel_id)
    if ch is not None:
        ch.last_delivery_status, ch.last_delivery_http = "ok" if error is None else "error", status
        ch.last_delivery_error, ch.last_delivery_at = row.error, now


def deliver_due(session_factory, *, now: dt.datetime | None = None, resolver=None, opener=None, limit: int = 50) -> int:
    """Send due outbox rows and return the number of HTTP attempts. Safe to run in several processes (compare-and-set claim)."""
    with session_factory() as db:
        due = list(db.scalars(select(NotificationDelivery.id).where(
            NotificationDelivery.status == "pending", NotificationDelivery.next_attempt_at <= (now or _now()))
            .order_by(NotificationDelivery.next_attempt_at, NotificationDelivery.created_at).limit(limit)))
    attempted = 0
    for row_id in due:
        t = now or _now()
        with session_factory() as db:
            claimed = db.execute(update(NotificationDelivery).where(
                NotificationDelivery.id == row_id, NotificationDelivery.status == "pending", NotificationDelivery.next_attempt_at <= t)
                .values(next_attempt_at=t + LEASE).execution_options(synchronize_session=False))
            db.commit()
            if claimed.rowcount != 1:
                continue
            row = db.get(NotificationDelivery, row_id)
            ch = db.get(NotificationChannel, row.channel_id) if row else None
            if ch is None:
                continue
            if not ch.enabled and row.event != TEST_EVENT:
                row.status = "cancelled"
                db.commit()
                continue
            message = (ch.kind, ch.secret_ciphertext, dict(row.payload))
        status, error = _send(*message, resolver=resolver, opener=opener)      # no transaction is held while waiting
        attempted += 1
        with session_factory() as db:
            row = db.get(NotificationDelivery, row_id)
            if row is not None:      # the channel may have been deleted meanwhile
                _record(db, row, status, error, now or _now())
                db.commit()
    return attempted


class Worker:
    """Background delivery thread. `wake()` sends newly queued rows without waiting for the next poll."""

    def __init__(self, session_factory, net: dict | None = None, interval: float = 10.0):
        self._sf, self._net, self._interval = session_factory, net or {}, interval
        self._wake, self._stop = threading.Event(), threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="arg-notify", daemon=True)
        self._thread.start()

    def wake(self) -> None:
        self._wake.set()

    def stop(self, timeout: float = 15.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout)

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            try:
                deliver_due(self._sf, **self._net)
            except Exception as e:      # keep the thread alive (DB restart etc.); type only, no payload or URL
                _log.warning("알림 전송 루프 오류: %s", type(e).__name__)
            self._wake.wait(self._interval)
