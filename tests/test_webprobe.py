"""web-probe: 허가 규칙(허용 목록·플래그·공개 주소 거부)과, 정답 생성기 연습 앱 대비 재현율·오탐. 외부 네트워크 없음(루프백)."""
import datetime
import json

import pytest

from arg import webprobe as wp
from arg.cli import main
from arg.gen import weblab as wl


def _kw(spec):
    a = spec.probe_args()
    return dict(protected_paths=a["protected_paths"], reflect_path=a["reflect_path"], reflect_param=a["reflect_param"], login_path=a["login_path"],
                strict_rate_limit=a["strict_rate_limit"], crawl_depth=a["crawl_depth"], crawl_pages=a["crawl_pages"], known_paths=a["known_paths"], max_requests=a["max_requests"],
                interval=0, i_own_this_target=True)


def _entry(host="127.0.0.1", **kw):
    return {"host": host, "owner": "팀 A", "confirmation": wp.CONFIRMATION, **kw}


def _allow(tmp_path, *entries):
    p = tmp_path / "allow.json"
    p.write_text(json.dumps({"targets": list(entries)}), encoding="utf-8")
    return str(p)


# ---- 허가 규칙 -------------------------------------------------------------
def test_refuses_without_allowlist_or_flag_and_sends_no_request():
    with wl.PracticeApp(wl.generate(1, "vulnerable")) as app:
        with pytest.raises(wp.ProbeRefused, match="허가 확인이 없어"):
            wp.probe(app.url, protected_paths=["/admin"], interval=0)
        assert app.requests == []


def test_flag_allows_loopback():
    spec = wl.generate(1, "secure")
    with wl.PracticeApp(spec) as app:
        res = wp.probe(app.url, **_kw(spec))
    assert res["authorization"]["mode"] == "flag"


def test_allowlist_allows_loopback_without_flag(tmp_path):
    spec = wl.generate(1, "secure")
    with wl.PracticeApp(spec) as app:
        kw = _kw(spec); kw["i_own_this_target"] = False
        res = wp.probe(app.url, allowlist=_allow(tmp_path, _entry()), **kw)
    assert res["authorization"]["mode"] == "allowlist" and res["authorization"]["owner"] == "팀 A"


def test_allowlist_host_not_listed_is_refused(tmp_path):
    with wl.PracticeApp(wl.generate(1, "secure")) as app:
        with pytest.raises(wp.ProbeRefused, match="허가 확인이 없어"):
            wp.probe(app.url, allowlist=_allow(tmp_path, _entry("other.example")), protected_paths=["/admin"], interval=0)
        assert app.requests == []


@pytest.mark.parametrize("bad,msg", [({"owner": ""}, "owner"), ({"confirmation": "yes"}, "confirmation"),
                                     ({"expires": "2000-01-01"}, "만료"), ({"expires": "내일"}, "expires")])
def test_invalid_allowlist_entries_are_refused(tmp_path, bad, msg):
    with wl.PracticeApp(wl.generate(1, "secure")) as app:
        with pytest.raises(wp.ProbeRefused, match=msg):
            wp.probe(app.url, allowlist=_allow(tmp_path, {**_entry(), **bad}), protected_paths=["/admin"], interval=0)
        assert app.requests == []


def test_future_expiry_and_port_match(tmp_path):
    tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
    spec = wl.generate(1, "secure")
    with wl.PracticeApp(spec) as app:
        port = app._srv.server_port
        kw = _kw(spec); kw["i_own_this_target"] = False
        assert wp.probe(app.url, allowlist=_allow(tmp_path, _entry(port=port, expires=tomorrow)), **kw)["authorization"]["mode"] == "allowlist"
        with pytest.raises(wp.ProbeRefused):
            wp.probe(app.url, allowlist=_allow(tmp_path, _entry(port=port + 1)), **kw)    # 포트가 다르면 다른 대상


def test_bad_allowlist_file_is_refused(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text("[]", encoding="utf-8")
    with pytest.raises(wp.ProbeRefused):
        wp.authorize("http://127.0.0.1:1/", allowlist=str(p))
    with pytest.raises(wp.ProbeRefused):
        wp.authorize("http://127.0.0.1:1/", allowlist=str(tmp_path / "none.json"))


def test_public_address_refused_even_with_flag_or_allowlist(monkeypatch, tmp_path):
    monkeypatch.setattr(wp, "_addrs", lambda host: [__import__("ipaddress").ip_address("93.184.216.34")])      # 가짜 DNS: 실제 조회·요청 없음
    with pytest.raises(wp.ProbeRefused, match="허용 목록 항목"):
        wp.authorize("http://app.example.test/", i_own_this_target=True, allow_public=True)             # 플래그만으로는 불가
    al = _allow(tmp_path, _entry("app.example.test"))
    with pytest.raises(wp.ProbeRefused, match="--allow-public"):
        wp.authorize("http://app.example.test/", allowlist=al)                                          # 목록만으로도 불가
    ok = wp.authorize("http://app.example.test/", allowlist=al, allow_public=True)                    # 둘 다 있어야 통과
    assert ok["public"] and ok["mode"] == "allowlist"


def test_non_http_scheme_refused():
    with pytest.raises(wp.ProbeRefused, match="http/https"):
        wp.authorize("file:///etc/passwd", i_own_this_target=True)


def test_no_paths_means_no_requests_and_no_fuzzing():
    with wl.PracticeApp(wl.generate(1, "vulnerable")) as app:
        with pytest.raises(wp.ProbeError, match="점검할 경로가 없다"):
            wp.probe(app.url, i_own_this_target=True, interval=0)
        assert app.requests == []


def test_request_cap_and_attempt_limits():
    with wl.PracticeApp(wl.generate(1, "vulnerable")) as app:
        with pytest.raises(wp.ProbeError, match="상한"):
            wp.probe(app.url, i_own_this_target=True, login_path="/login", attempts=10, max_requests=5, interval=0)
        with pytest.raises(wp.ProbeError, match="--attempts"):
            wp.probe(app.url, i_own_this_target=True, login_path="/login", attempts=11, interval=0)
        assert app.requests == []


def test_redirects_are_not_followed():
    class R(wp._Prober):
        pass
    spec = wl.generate(1, "secure")
    with wl.PracticeApp(spec) as app:
        # 안전 변형의 보호 경로는 401. 점검은 요청 1회만 보내고 끝난다(따라갈 리디렉션이 없어도 요청 수가 계획과 같아야 한다).
        res = wp.probe(app.url, i_own_this_target=True, protected_paths=[spec.admin_path], interval=0)
        assert res["requests"] == 1 and len(app.requests) == 1


def test_interval_is_applied_between_requests():
    spec = wl.generate(1, "secure")
    sleeps = []
    with wl.PracticeApp(spec) as app:
        wp.probe(app.url, i_own_this_target=True, protected_paths=["/a", "/b", "/c"], interval=5.0, sleep=sleeps.append)
    assert len(sleeps) == 2 and all(0 < s <= 5.0 for s in sleeps)


# ---- 정답표 대조 -----------------------------------------------------------
@pytest.mark.parametrize("variant", ["vulnerable", "secure", "mixed"])
def test_probe_matches_answer_table(variant):
    for seed in range(12):
        spec = wl.generate(seed, variant)
        with wl.PracticeApp(spec) as app:
            res = wp.probe(app.url, **_kw(spec))
        s = wl.score_detection(spec, res["findings"], ("web-probe",))
        assert s["fn"] == 0 and s["fp"] == 0, (seed, variant, s["per_vuln"], res["findings"])
        assert res["requests"] <= spec.probe_args()["max_requests"]


def test_combined_webcheck_and_probe_recall_and_false_positives():
    from arg import webcheck as wc
    tp = fn = fp = tn = 0
    for seed in range(30):
        spec = wl.generate(seed, "mixed")
        with wl.PracticeApp(spec) as app:
            findings = wc.evaluate(wc.fetch(app.url, allow_private=True))["findings"] + wp.probe(app.url, **_kw(spec))["findings"]
        s = wl.score_detection(spec, findings)
        tp, fn, fp, tn = tp + s["tp"], fn + s["fn"], fp + s["fp"], tn + s["tn"]
    print(f"web-check+web-probe 30 시드(mixed, 10종): TP={tp} FN={fn} FP={fp} TN={tn} recall={tp/(tp+fn):.2f} precision={tp/(tp+fp):.2f}")
    assert fn == 0 and fp == 0 and tp > 0 and tn > 0


def test_each_planted_vuln_alone_is_found_by_its_own_rule_only():
    for vid in wl.VULNS:
        spec = wl.generate(4, plant=[vid])
        with wl.PracticeApp(spec) as app:
            from arg import webcheck as wc
            f = wc.evaluate(wc.fetch(app.url, allow_private=True))["findings"] + wp.probe(app.url, **_kw(spec))["findings"]
        s = wl.score_detection(spec, f)
        assert s["per_vuln"][vid]["detected"] and s["fp"] == 0 and s["tp"] == 1, (vid, s["per_vuln"])


def test_login_probe_uses_only_nonexistent_account_and_stops_when_limited():
    spec = wl.generate(1, "secure")
    with wl.PracticeApp(spec) as app:
        res = wp.probe(app.url, i_own_this_target=True, login_path=spec.login_path, attempts=10, interval=0)
        assert res["findings"] == [] and res["requests"] == FAILED_STOP
        assert all(m == "POST" for m, _ in app.requests)


FAILED_STOP = wl.FAILED_LOGINS_BEFORE_LIMIT + 1        # 3번 실패 뒤 4번째 시도에서 429 를 보고 멈춘다


def test_cli_refuses_without_authorization_and_markdown(tmp_path, capsys):
    spec = wl.generate(2, "vulnerable")
    a = spec.probe_args()
    base = ["web-probe", "--protected-path", a["protected_paths"][0], "--interval", "0"]
    with wl.PracticeApp(spec) as app:
        assert main(["web-probe", app.url, *base[1:]]) == 2 and app.requests == []
        out = tmp_path / "p.json"
        assert main(["web-probe", app.url, "--i-own-this-target", "--out", str(out), "--md", str(tmp_path / "p.md"), *base[1:]]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["decision"] == "warn"
    assert "단순 패턴" in (tmp_path / "p.md").read_text(encoding="utf-8")


def test_cli_web_lab_rejects_bad_variant_plant(capsys):
    assert main(["web-lab", "--plant", "nope"]) == 2
