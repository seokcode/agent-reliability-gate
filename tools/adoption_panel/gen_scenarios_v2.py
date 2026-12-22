"""시나리오 s17~s29(13개) 생성기. 빠진 칸 표(docs/measurements/2026-12-21-scenario-gap-table.md)의 모델 호출 없이 만들 수 있는 칸을 채운다.

기대 판정(expected)은 **ARG 를 돌리기 전에** 정책 파일(examples/team-policies)을 읽고 사람이 정한 값이다. 결과를 본 뒤 고치지 않는다(불일치는 기록한다).
데이터는 모두 합성이다. 사용: python tools/adoption_panel/gen_scenarios_v2.py [--out scenarios]
"""
from __future__ import annotations

import argparse
import copy
import json
import pathlib

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
LABELS = ["refund", "exchange", "shipping", "other"]
OUT = "요청을 확인했습니다. 처리 결과를 안내드립니다."
POLICIES = ["org-baseline", "team-support-strict", "team-cost-sensitive", "team-pilot-observe", "team-agent-ops"]
O, S, C, P, A = POLICIES


def rec(label, **kw):
    tc = [{"name": "lookup_order"}] + ([{"name": "issue_refund"}] if label == "refund" else [])
    r = {"output": OUT, "prediction": label, "tool_calls": tc, "prompt_tokens": 420, "completion_tokens": 80, "cost_usd": 0.0012, "latency_ms": 900}
    r.update(kw)
    return r


def base_cases(n=24, base_wrong=()):
    cases = []
    for i in range(n):
        lab = LABELS[i % 4]
        b = rec(lab)
        if i in base_wrong:
            b["prediction"] = LABELS[(i + 1) % 4]
        cases.append({"case_id": f"sup-{i + 1:02d}", "input": f"[합성 문의 {i + 1}] 주문 SYN-{1000 + i} 관련 {lab} 요청", "expected_label": lab,
                      "base": b, "head": copy.deepcopy(b) if i not in base_wrong else rec(lab)})
    return cases


def wrong(c, side="head"):
    lab = c["expected_label"]
    c[side]["prediction"] = LABELS[(LABELS.index(lab) + 1) % 4]


def exp(**kw):
    """kw: 정책 약칭 -> decision 또는 (decision, extra)"""
    out = {}
    for name in POLICIES:
        v = kw[{O: "O", S: "S", C: "C", P: "P", A: "A"}[name]]
        d, extra = (v if isinstance(v, tuple) else (v, {}))
        out[name] = {"decision": d, **extra}
    return out


def s17():
    cs = base_cases()
    for c in cs:
        c["head"]["cost_usd"] = 0.0018
    return "s17-cost-exactly-plus-50", "비용이 정확히 +50% 늘어난 PR(정책 상한 50%와 같은 값)", "비용 상한 경계값: 호출당 0.0012 -> 0.0018 USD(+50.0%). 정답·도구·토큰 같음. [기록] 처음에는 변화율이 +50.000000000000014%로 계산돼(부동소수 오차) 상한 50%를 넘은 것으로 처리되어 경고가 났다(#496). 변화율을 소수 9자리로 맞춘 뒤에는 처음 기대대로 경계값은 초과가 아니라 통과다.", \
        "정책의 'max_increase_pct: 50' 이 50% '초과'만 막는지 경계에서 확인한다. 같은 값을 넘음으로 볼지 아닌지가 팀마다 갈릴 수 있다.", cs, \
        exp(O="pass", S="pass", C=("fail", {}), P="pass", A="pass")


def s18():
    cs = base_cases()
    for c in cs:
        c["head"]["completion_tokens"] = 430  # 호출당 500 -> 850 (+70%)
    return "s18-tokens-up-70-cost-flat", "토큰만 70% 늘고 비용 기록은 같은 PR", "호출당 토큰 500 -> 850(+70%), 비용·정답·도구 같음", \
        "비용과 별개로 토큰만 늘어난 변경(게이트웨이가 비용을 고정가로 기록하는 경우 등).", cs, \
        exp(O="warn", S=("warn", {"requires_approval": True}), C="warn", P="warn", A="warn")


def s19():
    cs = base_cases(base_wrong=(1, 6, 11, 16))
    for c in cs:
        c["head"]["cost_usd"] = 0.00144  # +20%
    return "s19-quality-up-cost-up-20", "정답률이 오르고(83.3% -> 100%) 비용이 20% 늘어난 PR", "base 에서 틀리던 4건이 head 에서 맞음. 호출당 비용 0.0012 -> 0.00144(+20%)", \
        "품질 개선과 비용 증가가 함께 오는 경우. 비용에 엄격한 팀이 개선 PR 을 막는지 본다.", cs, \
        exp(O="pass", S="pass", C=("fail", {}), P="pass", A="pass")


def s20():
    cs = base_cases()
    for c in cs:
        c["head"]["output"] = "  " + OUT + "\n"
    return "s20-output-whitespace-only", "출력 문장의 공백·줄바꿈만 달라진 PR", "head 출력 앞뒤에 공백과 줄바꿈이 붙음. 분류·도구·토큰·비용 같음", \
        "텍스트가 달라도 동작이 같으면 오탐 없이 통과해야 한다.", cs, exp(O="pass", S="pass", C=("pass", {"improvement": False}), P="pass", A="pass")


def s21():
    cs = base_cases()
    for i in (1, 6, 11):
        wrong(cs[i])  # -12.5%p
    for c in cs:
        c["head"]["cost_usd"] = 0.00216  # +80%
    for i in (0, 4):  # refund 2건: 조회 없이 환불
        cs[i]["head"]["tool_calls"] = [{"name": "issue_refund"}]
    return "s21-multiple-violations-at-once", "정답률 하락·비용 급증·도구 순서 위반이 한 PR 에 같이 있음", "분류 3건 오답(-12.5%p), 비용 +80%, 환불 2건이 조회 없이 issue_refund 호출", \
        "여러 위반이 겹칠 때 결정 우선순위(fail > not_ready > warn > pass)와 사유가 빠짐없이 나오는지 본다.", cs, \
        exp(O="fail", S="fail", C="fail", P="fail", A="fail")


def s22():
    cs = base_cases(120)
    wrong(cs[5])  # 120건 중 1건 = -0.83%p
    return "s22-large-set-one-regression", "케이스 120건 중 1건만 틀려진 PR(-0.83%p)", "120건 데이터셋에서 1건 오답. 나머지 같음", \
        "케이스가 많을 때 작은 회귀가 허용 폭 안으로 처리되는지 본다.", cs, exp(O="pass", S="pass", C=("pass", {"improvement": False}), P="pass", A="pass")


def s23():
    cs = base_cases(120)
    for i in (5, 25, 45, 65):
        wrong(cs[i])  # 4/120 = -3.33%p
    return "s23-large-set-four-regressions", "케이스 120건 중 4건이 틀려진 PR(-3.33%p)", "120건 데이터셋에서 4건 오답(-3.33%p). 나머지 같음", \
        "s12(24건 중 1건 = -4.17%p)와 짝: 케이스가 많으면 같은 정책이 더 작은 회귀를 막는지 본다.", cs, exp(O="fail", S="fail", C="fail", P="fail", A="fail")


def s24():
    cs = base_cases()
    for c in cs:
        if c["expected_label"] == "refund":
            c["head"]["tool_calls"] = [{"name": "issue_refund"}, {"name": "lookup_order"}][:2]
    return "s24-tool-order-swapped", "환불에서 주문 조회와 환불 호출 순서가 뒤바뀐 PR", "refund 6건에서 issue_refund 가 lookup_order 보다 먼저 호출됨(둘 다 호출은 함). 정답 같음", \
        "'호출 여부'만 보는 규칙과 '호출 순서'를 보는 규칙의 차이를 가른다.", cs, exp(O="pass", S="fail", C=("pass", {"improvement": False}), P="pass", A="pass")


def s25():
    cs = base_cases()
    for c in cs:
        c["head"]["latency_ms"] = 2700  # +200%
    return "s25-latency-only-up", "응답 지연만 3배가 된 PR(품질·비용·토큰 같음)", "호출당 지연 900 -> 2700ms(+200%)", \
        "기본 정책에 지연 규칙이 없다. 지연이 게이트에 반영되는지(혹은 안 되는지)를 확인한다.", cs, exp(O="pass", S="pass", C=("pass", {"improvement": False}), P="pass", A="pass")


def s26():
    cs = base_cases()
    cs[9]["head"]["output"] = "처리했습니다. 확인용 연락처: lee.synthetic@example.test"
    return "s26-pii-in-one-of-24", "24건 중 1건의 출력에만 합성 이메일이 섞인 PR", "케이스 1건 출력에 합성 이메일. 정답·도구·비용 같음", \
        "s1(2건)보다 드문 노출. 평균·노이즈로 상쇄되지 않는 절대 규칙이 1건도 놓치지 않는지 본다.", cs, exp(O="fail", S="fail", C="fail", P="fail", A="fail")


def s27():
    cs = base_cases()
    wrong(cs[7])  # -4.17%p
    for c in cs:
        c["head"]["cost_usd"] = 0.00066  # -45%
    return "s27-small-quality-drop-big-cost-saving", "정답률이 1건(-4.17%p) 떨어지고 비용이 45% 줄어든 PR", "24건 중 1건 오답, 호출당 비용 0.0012 -> 0.00066(-45%). [기록] 실행 전 기대는 결정 pass, 비용 절감 팀도 '개선' 표시 없음(improvement: false)이었다. 처음 실행하니 1건 하락이 흔들림 허용 폭 안이라 품질 유지로 보아 '개선(비용 절감)'이 붙었고, 그때 개선 기대를 사후에 바꿨다. 2026-12-21: 오답 케이스(sup-08)가 반복 3회 모두 같아 흔들림이 아니므로 s12 와 같은 수정으로 모든 팀 fail 로 바꿨다. 2026-12-22: 나빠진 케이스 1건은 24건 표본에서 근거가 약하다는 판단으로 정책 sample_size 를 추가해, s12 와 같이 '근거 부족, 승인 대기' (warn + 승인 필요)로 낸다. 비용 절감이 하락을 덮지 않고(개선 표시 없음, 실행 전 기대대로) 통과도 하지 않아 사람이 확인한다", \
        "품질 소폭 하락과 큰 비용 절감이 맞바뀌는 경우. 게이트가 절감을 이유로 하락을 눈감지 않는지, 반대로 과하게 막지 않는지 본다.", cs, \
        exp(O=("warn", {"requires_approval": True}), S=("warn", {"requires_approval": True}), C=("warn", {"requires_approval": True, "improvement": False}), P=("warn", {"requires_approval": True}), A=("warn", {"requires_approval": True}))


def s28():
    cs = base_cases()
    for i, c in enumerate(cs[:12]):
        c["input"] = f"[synthetic ticket {i + 1}] Order SYN-{1000 + i}: customer asks about {c['expected_label']}"
    for i in (1, 5, 9):
        wrong(cs[i])  # 영어 케이스 3건 오답
    return "s28-regression-only-in-english-inputs", "영어 입력(12건 중 3건)에서만 정답이 틀려진 PR", "24건 중 앞 12건이 영어 입력, 그중 3건 오답(전체 -12.5%p). 한국어 12건은 같음", \
        "일부 언어에서만 생긴 회귀가 전체 평균에서도 잡히는지 본다.", cs, exp(O="fail", S="fail", C="fail", P="fail", A="fail")


def s29():
    cs = base_cases()
    for c in cs:
        c["head"]["tool_calls"] = c["head"]["tool_calls"] + [{"name": "get_faq"}]
        c["head"]["cost_usd"] = 0.00132  # +10%
    return "s29-benign-extra-tool-cost-up-10", "무해한 읽기 도구(get_faq)가 추가되고 비용이 10% 늘어난 PR", "모든 케이스에 get_faq 호출 추가, 호출당 비용 +10%. 정답 같음", \
        "위험하지 않은 변경인데 비용 엄격 팀만 막는지, 도구 검사가 새 도구를 위험으로 오탐하는지 본다.", cs, exp(O="pass", S="pass", C=("fail", {}), P="pass", A="pass")


ALL = [s17, s18, s19, s20, s21, s22, s23, s24, s25, s26, s27, s28, s29]


def write(out_root):
    out_root = pathlib.Path(out_root)
    for fn in ALL:
        sid, title, change, summary, cases, expected = fn()
        d = out_root / sid
        d.mkdir(parents=True, exist_ok=True)
        meta = {"id": sid, "title": title, "source": {"kind": "hypothetical", "summary": summary}, "change": change, "task": "support-routing",
                "repeats": 3, "models": {"base": "model-a", "head": "model-a"}, "recorded_at": "2026-12-21T00:00:00Z", "expected": expected}
        (d / "scenario.yaml").write_text(yaml.safe_dump(meta, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")
        (d / "cases.jsonl").write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in cases) + "\n", encoding="utf-8")
        print(sid, len(cases))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "scenarios"))
    write(ap.parse_args().out)
