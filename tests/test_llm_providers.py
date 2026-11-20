"""이슈 #324 백엔드: 비밀값 암호화(secretbox), SSRF 방어(netguard), 제공사·역할 서비스. 네트워크·모델 호출 없음(가짜 resolver·opener)."""
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from arg import netguard, secretbox
from arg.db.models import Base, LlmModelRole, LlmProvider
from arg.db.session import make_session_factory
from arg.llm import service

KEY1, KEY2 = secretbox.generate_key(), secretbox.generate_key()
PUBLIC = "93.184.216.34"


def resolver_for(*ips):
    def r(host, port, type=None):
        return [(2, 1, 6, "", (ip, port)) for ip in ips]
    return r


def opener_with(status=200, models=("gpt-6-luna", "gpt-6-mini", "o9-reasoning"), seen=None):
    def op(scheme, ip, port, host, method, target, headers, body, timeout):
        if seen is not None:
            seen.append({"ip": ip, "host": host, "target": target, "headers": dict(headers)})
        return status, {}, json.dumps({"data": [{"id": m} for m in models]}).encode()
    return op


# ---------------------------------------------------------------- secretbox
def test_secretbox_roundtrip_rotation_and_failures(monkeypatch):
    env = {"ARG_SECRET_KEYS": KEY1}
    ct = secretbox.encrypt("sk-live-abc123", env)
    assert "sk-live-abc123" not in ct and secretbox.decrypt(ct, env) == "sk-live-abc123"
    assert secretbox.encrypt("sk-live-abc123", env) != ct                                  # 같은 평문도 매번 다른 암호문
    rot = {"ARG_SECRET_KEYS": f"{KEY2},{KEY1}"}                                            # 새 키가 앞, 이전 키는 복호화만
    assert secretbox.decrypt(ct, rot) == "sk-live-abc123"
    ct2 = secretbox.rotate(ct, rot)
    assert secretbox.decrypt(ct2, {"ARG_SECRET_KEYS": KEY2}) == "sk-live-abc123"            # 이전 키를 빼도 풀린다
    with pytest.raises(secretbox.SecretBoxError):
        secretbox.decrypt(ct, {"ARG_SECRET_KEYS": KEY2})                                    # 다른 키로는 복호화 거부
    with pytest.raises(secretbox.SecretBoxError):
        secretbox.encrypt("x", {})                                                          # 키가 없으면 평문으로 저장하지 않는다
    with pytest.raises(secretbox.SecretBoxError):
        secretbox.encrypt("x", {"ARG_SECRET_KEYS": "not-a-fernet-key"})
    assert secretbox.available(env) and not secretbox.available({})
    fp = secretbox.fingerprint("sk-live-abc123")
    assert len(fp) == 8 and fp == secretbox.fingerprint("sk-live-abc123") != secretbox.fingerprint("sk-live-abc124")


# ---------------------------------------------------------------- netguard
@pytest.mark.parametrize("ip", ["10.0.0.5", "172.16.3.4", "192.168.1.1", "127.0.0.1", "169.254.169.254", "100.64.1.1", "0.0.0.1",
                                "224.0.0.1", "::1", "fe80::1", "fc00::1", "::ffff:10.0.0.1", "::ffff:169.254.169.254"])
def test_blocked_addresses(ip):
    assert netguard.is_blocked_ip(ip)


def test_public_addresses_are_not_blocked():
    assert not netguard.is_blocked_ip(PUBLIC) and not netguard.is_blocked_ip("2606:4700:4700::1111")


@pytest.mark.parametrize("url,why", [
    ("http://api.openai.com/v1", "https"), ("https://user:pw@api.openai.com/", "계정"), ("https:///x", "호스트"), ("", "비어"),
    ("https://127.0.0.1/", "허용되지"), ("https://169.254.169.254/latest/meta-data", "허용되지"), ("https://[::1]/", "허용되지"),
    ("ftp://api.openai.com/", "https"),
])
def test_unsafe_urls_are_rejected(url, why):
    with pytest.raises(netguard.UnsafeUrl) as e:
        netguard.validate_url(url, resolver=resolver_for(PUBLIC))
    assert why in str(e.value)


def test_hostname_resolving_to_private_or_mixed_addresses_is_rejected():
    with pytest.raises(netguard.UnsafeUrl):
        netguard.validate_url("https://evil.example/", resolver=resolver_for("10.1.2.3"))
    with pytest.raises(netguard.UnsafeUrl):
        netguard.validate_url("https://evil.example/", resolver=resolver_for(PUBLIC, "169.254.169.254"))     # 하나라도 걸리면 거부
    with pytest.raises(netguard.UnsafeUrl):
        netguard.validate_url("https://nx.example/", resolver=lambda *a, **k: (_ for _ in ()).throw(OSError("nxdomain")))


def test_allowed_host_list_and_explicit_private_allowance():
    ok = netguard.validate_url("https://api.openai.com/v1/models?x=1", allow_hosts=("api.openai.com",), resolver=resolver_for(PUBLIC))
    assert ok["host"] == "api.openai.com" and ok["port"] == 443 and ok["target"] == "/v1/models?x=1" and ok["ips"] == [PUBLIC]
    with pytest.raises(netguard.UnsafeUrl):
        netguard.validate_url("https://api.evil.com/", allow_hosts=("api.openai.com",), resolver=resolver_for(PUBLIC))
    priv = netguard.validate_url("http://gw.internal:4000/", allow_private=("gw.internal",), resolver=resolver_for("10.9.9.9"))
    assert priv["scheme"] == "http" and priv["ips"] == ["10.9.9.9"]                                   # 관리자가 명시한 호스트만 사설·http 허용
    with pytest.raises(netguard.UnsafeUrl):
        netguard.validate_url("http://other.internal/", allow_private=("gw.internal",), resolver=resolver_for("10.9.9.9"))


def test_request_connects_to_the_validated_ip_with_original_host_and_never_follows_redirects():
    seen = []
    st, _, body = netguard.safe_request("GET", "https://api.openai.com/v1/models", {"Authorization": "Bearer k"}, resolver=resolver_for(PUBLIC),
                                        opener=opener_with(seen=seen))
    assert st == 200 and seen[0]["ip"] == PUBLIC and seen[0]["host"] == "api.openai.com" and seen[0]["headers"]["Host"] == "api.openai.com"
    redirect = lambda *a: (302, {"location": "http://169.254.169.254/"}, b"")
    with pytest.raises(netguard.UnsafeUrl) as e:
        netguard.safe_request("GET", "https://api.openai.com/", resolver=resolver_for(PUBLIC), opener=redirect)
    assert "리다이렉트" in str(e.value)
    calls = []

    def flaky(scheme, ip, *a):
        calls.append(ip)
        if ip == "93.184.216.1":
            raise OSError("refused")
        return 200, {}, b"{}"
    safe = netguard.safe_request("GET", "https://x.example/", resolver=resolver_for("93.184.216.1", PUBLIC), opener=flaky)
    assert safe[0] == 200 and calls == ["93.184.216.1", PUBLIC]                                      # 안 되면 다음(검사 통과한) 주소


# ---------------------------------------------------------------- service
@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("ARG_SECRET_KEYS", KEY1)
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    with make_session_factory(eng)() as s:
        yield s


def mk(db, name="openai-main", kind="openai", **kw):
    return service.create_provider(db, "root", name=name, kind=kind, api_key="sk-secret-value-1", resolver=resolver_for(PUBLIC), **kw)


def test_create_stores_only_ciphertext_and_rejects_bad_input(db):
    p = mk(db)
    db.commit()
    row = db.get(LlmProvider, p.id)
    assert "sk-secret-value-1" not in row.secret_ciphertext and secretbox.decrypt(row.secret_ciphertext) == "sk-secret-value-1"
    assert row.base_url == "https://api.openai.com" and row.key_fingerprint == secretbox.fingerprint("sk-secret-value-1")
    pub = service.public(row)
    assert pub["key_set"] is True and "secret_ciphertext" not in pub and "api_key" not in pub and "sk-secret" not in json.dumps(pub)
    with pytest.raises(service.LlmError):
        mk(db)                                                                                         # 이름 중복
    with pytest.raises(service.LlmError):
        service.create_provider(db, "root", name="x", kind="nope", api_key="k")
    with pytest.raises(service.LlmError):
        service.create_provider(db, "root", name="c", kind="openai_compatible", api_key="k", resolver=resolver_for(PUBLIC))      # base URL 필수
    with pytest.raises(service.LlmError) as e:
        service.create_provider(db, "root", name="m", kind="openai_compatible", api_key="k", base_url="https://169.254.169.254/v1")
    assert "base URL" in str(e.value)
    with pytest.raises(service.LlmError):
        service.create_provider(db, "root", name="o", kind="openai", api_key="k", base_url="https://api.evil.com", resolver=resolver_for(PUBLIC))


def test_create_fails_without_master_key_and_never_stores_plaintext(db, monkeypatch):
    monkeypatch.delenv("ARG_SECRET_KEYS")
    with pytest.raises(service.LlmError) as e:
        mk(db, name="nokey")
    assert "ARG_SECRET_KEYS" in str(e.value) and db.query(LlmProvider).count() == 0


def test_connection_test_lists_filtered_models_and_records_failures(db):
    p = mk(db, allow_patterns=["gpt-*", "o9-*"], deny_patterns=["gpt-6-mini"])
    seen = []
    res = service.test_provider(db, p, resolver=resolver_for(PUBLIC), opener=opener_with(seen=seen))
    assert res["ok"] and res["models"] == ["gpt-6-luna", "o9-reasoning"] and p.models_cache == res["models"] and p.last_test_status == "ok"
    assert seen[0]["headers"]["Authorization"] == "Bearer sk-secret-value-1" and seen[0]["target"] == "/v1/models"      # 복호화한 키로 제공사에만 보낸다
    bad = service.test_provider(db, p, resolver=resolver_for(PUBLIC), opener=opener_with(status=401))
    assert not bad["ok"] and "인증" in bad["error"] and p.last_test_status == "error" and p.models_cache == ["gpt-6-luna", "o9-reasoning"]
    assert "sk-secret-value-1" not in json.dumps(bad) and "sk-secret-value-1" not in (p.last_test_error or "")
    odd = service.test_provider(db, p, resolver=resolver_for(PUBLIC), opener=lambda *a: (200, {}, b"<html>"))
    assert not odd["ok"] and "JSON" in odd["error"]


def test_anthropic_uses_its_own_headers(db):
    p = service.create_provider(db, "root", name="ant", kind="anthropic", api_key="ak-1", resolver=resolver_for(PUBLIC))
    seen = []
    service.test_provider(db, p, resolver=resolver_for(PUBLIC), opener=opener_with(models=("claude-x",), seen=seen))
    assert seen[0]["headers"]["x-api-key"] == "ak-1" and seen[0]["headers"]["anthropic-version"] and "Authorization" not in seen[0]["headers"]


def test_update_rotates_key_clears_cache_and_reports_changed_names_only(db):
    p = mk(db)
    service.test_provider(db, p, resolver=resolver_for(PUBLIC), opener=opener_with())
    old_fp = p.key_fingerprint
    r = service.update_provider(db, p, api_key="sk-secret-value-2", enabled=False)
    assert set(r["changed"]) == {"api_key", "enabled"} and p.key_fingerprint != old_fp and p.models_cache is None and p.last_test_status is None
    assert secretbox.decrypt(p.secret_ciphertext) == "sk-secret-value-2" and "sk-secret" not in json.dumps(r)
    assert service.update_provider(db, p, enabled=False)["changed"] == []                              # 바뀐 게 없으면 아무것도 안 바뀐다


def test_roles_need_known_models_warn_same_provider_and_follow_enabled_state(db):
    a = mk(db, name="up", kind="upstage")
    b = mk(db, name="oa")
    service.test_provider(db, a, resolver=resolver_for(PUBLIC), opener=opener_with(models=("solar-pro4", "solar-mini4")))
    service.test_provider(db, b, resolver=resolver_for(PUBLIC), opener=opener_with())
    with pytest.raises(service.LlmError):
        service.set_role(db, "root", "cross_judge", "typo-model")
    with pytest.raises(service.LlmError):
        service.set_role(db, "root", "weird_role", "solar-pro4")
    service.set_role(db, "root", "main_judge", "solar-pro4")
    same = service.set_role(db, "root", "cross_judge", "solar-mini4")
    assert any("같은 제공사" in w for w in same["warnings"])
    diff = service.set_role(db, "root", "cross_judge", "gpt-6-luna")
    assert diff["warnings"] == [] and diff["provider"] == "oa"
    assert service.effective_role(db, "cross_judge") == "gpt-6-luna" and service.roles(db)["cross_judge"]["provider"] == "oa"
    service.update_provider(db, b, enabled=False)
    assert service.effective_role(db, "cross_judge") is None                                           # 제공사가 꺼지면 Helm 값으로 되돌아간다
    assert [m["model_id"] for m in service.all_models(db)] == ["solar-mini4", "solar-pro4"]
    service.update_provider(db, b, enabled=True)
    assert service.delete_provider(db, b) == ["cross_judge"] and db.query(LlmModelRole).count() == 1  # 삭제하면 그 제공사를 쓰던 용도도 해제
    assert service.clear_role(db, "main_judge") and not service.clear_role(db, "main_judge")
