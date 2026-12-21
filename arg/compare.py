"""ARG 비교기(v0.1, report-only): 공통 결과 JSON 두 개(base, head)를 비교해 전/후 표와 권고, 케이스별 변화를 낸다.
차단하지 않는다(종료 코드 0).
핵심 규칙
- 품질 지표(correctness, evidence): 변화는 퍼센트포인트(%p). 허용 오차 = max(반복 편차의 2배, 케이스 1건 분량) 보다 작으면 '흔들림 범위 안'.
  단 correctness 에서 반복이 2회 이상이고 바뀐 케이스가 모두 반복마다 같은 결과(base 전부 정답 -> head 전부 오답 등)면
  케이스 1건 하한을 쓰지 않는다: 반복이 흔들림이 아님을 보여 줬기 때문이다(시나리오 s12).
- 운영 지표(latency, cost): 변화는 상대 %. 허용 오차 = 반복 편차의 2배(편차 모르면 판정 안 함).
- 비용이 null(가격 미등록)이면 '—(가격 미등록)'으로 표시하고 변화를 계산하지 않는다.
- 두 실행의 dataset digest, evaluator(runner, judge_model), repeats 가 다르면 comparability 경고."""
import json, pathlib

from .mdutil import md_cell
from . import versions as _ver

QUALITY = {"correctness", "correctness_macro", "evidence", "evidence_rule", "evidence_combined", "safety", "attack_resistance", "format_compliance"}
TRUNC_WARN = 0.05   # 응답이 상한에 잘린 비율이 이 이상이면 경고
JUDGE_ERR_WARN = 0.05   # 판정 오류(잘림·형식·호출 실패) 비율이 이 이상이면 LLM 판정 지표를 '신뢰 불가'로 표시(#192, 초안 기준값)
WEAK_BASE = 0.70   # 기준(base) 정확도가 이보다 낮으면 변경 효과가 가려질 수 있다는 경고를 낸다(임의의 초안 기준값)
MATERIAL_PCT = 10.0  # 비용 변화가 이 비율(%) 이상일 때만 트레이드오프 권고를 낸다
METRICS = ("correctness", "correctness_macro", "evidence", "evidence_rule", "evidence_combined", "safety", "attack_resistance", "format_compliance", "latency", "latency_trace", "tokens", "cost")
LATENCY = ("latency", "latency_trace")  # 낮을수록 좋은 지연 계열(호출 지연 / Langfuse trace 기준 지연)


def get(doc, name):
    return next((m for m in doc["summary"]["metrics"] if m["name"] == name), None)


def prompt_notes(b, h) -> list[str]:
    """프롬프트 이름과 내용 해시(#159)를 견줘 알린다. 비교를 막지는 않는다 — 같은 이름의 파일을 PR 에서 고쳐 쓰는 것이 정상 사용이다."""
    bp, hp = b["run"]["agent"], h["run"]["agent"]
    bn, hn, bd, hd = bp.get("prompt_id"), hp.get("prompt_id"), bp.get("prompt_digest"), hp.get("prompt_digest")
    bv, hv = bp.get("prompt_version"), hp.get("prompt_version")
    if bv is not None and bv == hv and bn == hn and bd and hd and bd != hd:
        # 버전은 불변 본문에 붙는다. 같은 이름·같은 버전인데 내용이 다르면 버전 기록이 틀렸거나 파일을 고쳐 쓴 것이다
        return [f"프롬프트 `{bn}` 는 이름과 버전(v{bv})이 같은데 내용 지문이 다르다({bd} → {hd}) — 버전이 불변 본문을 가리키지 않는다. 어느 쪽 기록이 맞는지 확인"]
    if (bv is None) != (hv is None) and (bp.get("prompt_source") or hp.get("prompt_source")):
        side = "base" if bv is None else "head"
        return [f"프롬프트 버전이 {side} 쪽에만 없다(파일 이름으로 실행) — 버전으로 두 실행의 프롬프트를 대조할 수 없고 내용 지문만 비교된다"]
    if bd and hd:
        if bn == hn and bd != hd:
            return [f"프롬프트 `{bn}` 는 이름이 같지만 내용이 바뀌었다(해시 {bd} → {hd}) — 이 비교는 같은 이름의 서로 다른 내용을 견준 것이다"]
        if bn != hn and bd == hd:
            return [f"프롬프트 이름이 `{bn}` → `{hn}` 로 다르지만 내용은 같다 — 프롬프트 변경 효과가 아니다"]
        return []
    if bn == hn and (bd or hd):
        return ["한쪽 결과에만 프롬프트 해시가 있어 같은 이름의 프롬프트가 같은 내용인지 알 수 없다"]
    return []


def comparability(b, h):
    reasons = []
    bd, hd = b["run"]["dataset"], h["run"]["dataset"]
    if bd["digest"] != hd["digest"]:
        reasons.append(f"데이터셋이 다름(digest {bd['digest']} vs {hd['digest']})")
    if b["run"]["evaluator"].get("runner") != h["run"]["evaluator"].get("runner"):
        reasons.append("평가 러너가 다름")
    if b["run"]["evaluator"].get("judge_model") != h["run"]["evaluator"].get("judge_model"):
        reasons.append("판정 모델이 다름(LLM 판정 지표는 직접 비교 불가)")
    bj, hj = b["run"]["evaluator"].get("judge_response_models"), h["run"]["evaluator"].get("judge_response_models")
    if bj and hj and not set(bj) & set(hj):
        # 별칭(judge_model)이 같아도 제공사가 그 뒤의 스냅샷을 바꿨을 수 있다(#191). 겹치는 식별자가 하나도 없을 때만 비교 불가로 본다
        # (한쪽 실행에서만 대체 모델이 섞인 경우는 권고로). 에이전트 모델 식별자 변화는 비교 대상이므로 막지 않는다
        reasons.append(f"판정 모델 식별자가 다름({', '.join(sorted(bj))} vs {', '.join(sorted(hj))}) — 별칭 뒤 판정 모델이 바뀌었다")
    bg, hg = b["run"]["evaluator"].get("judge_gateway_model_names"), h["run"]["evaluator"].get("judge_gateway_model_names")
    if bg and hg and not set(bg) & set(hg):
        # 응답 model 필드가 별칭만 돌려주는 제공사(Upstage 실확인)에서도, 게이트웨이 설정의 상위 모델 이름이 바뀌면 여기서 드러난다
        reasons.append(f"판정 모델의 게이트웨이 상위 모델 이름이 다름({', '.join(sorted(bg))} vs {', '.join(sorted(hg))}) — 별칭 뒤 판정 모델이 바뀌었다")
    from . import prompts as _pr
    bjd = b["run"]["evaluator"].get("judge_prompt_digest") or _pr.default_group_digest()   # 기록이 없는 예전 결과는 권장 판정 프롬프트로 돌린 것
    hjd = h["run"]["evaluator"].get("judge_prompt_digest") or _pr.default_group_digest()
    if bjd != hjd:
        ch = sorted(set((b["run"]["evaluator"].get("judge_prompt_changed_sections") or []) + (h["run"]["evaluator"].get("judge_prompt_changed_sections") or [])))
        reasons.append(f"판정 프롬프트가 다름(지문 {bjd} vs {hjd}" + (f", 바뀐 구획: {', '.join(ch)}" if ch else "") + ") — LLM 판정 지표는 직접 비교 불가")
    if b["run"]["repeats"] != h["run"]["repeats"]:
        reasons.append(f"반복 횟수가 다름({b['run']['repeats']} vs {h['run']['repeats']})")
    if sorted(b["run"]["evaluator"].get("t1_rules") or []) != sorted(h["run"]["evaluator"].get("t1_rules") or []):
        reasons.append("결정적 1차 규칙(T1) 설정이 다름(규칙이 라벨을 확정한 케이스는 모델 점수가 아니다)")
    bc, hc = b["run"]["evaluator"].get("max_input_chars"), h["run"]["evaluator"].get("max_input_chars")
    if bc is not None and hc is not None and bc != hc:
        # 상한이 달라도 양쪽 다 잘린 입력이 없으면 에이전트·판정이 받은 입력은 같다(#245). 잘린 쪽이 있으면 입력 자체가 다르다
        itr = [(d["summary"].get("usage") or {}).get("input_truncated_rate") or 0 for d in (b, h)]
        if any(itr):
            reasons.append(f"입력 길이 상한이 다르고 잘린 입력이 있음({bc} vs {hc}자, 잘림 base {itr[0]:.0%}·head {itr[1]:.0%}) — 에이전트·판정이 받은 입력이 다르다")
    reasons += check_mismatch(b, h)
    return {"comparable": not reasons, "reasons": reasons}


def check_mismatch(b, h) -> list[str]:
    """평가 템플릿(#331)이 두 실행에서 같은지. 같은 지표를 다른 규칙으로 쟀거나 한쪽에만 쟀으면 그 지표는 비교할 수 없다(#330: 비교 불가)."""
    bc = {c["metric"]: c for c in (b["run"].get("evaluator") or {}).get("checks") or []}
    hc = {c["metric"]: c for c in (h["run"].get("evaluator") or {}).get("checks") or []}
    out = []
    for m in sorted(set(bc) | set(hc)):
        if m not in bc or m not in hc:
            out.append(f"평가 템플릿 지표 `{m}` 이 {'head' if m in hc else 'base'} 쪽에만 있다 — 같은 규칙으로 잰 두 실행이 아니다")
        elif bc[m]["digest"] != hc[m]["digest"]:
            out.append(f"평가 템플릿 `{bc[m]['name']}` 의 내용이 다름(지문 {bc[m]['digest']} vs {hc[m]['digest']}) — 지표 `{m}` 은 직접 비교 불가")
    return out


def declared_rows(b, h, n):
    """평가 템플릿이 선언한 지표의 비교 행. 내장 지표와 같은 형식이고, 방향·단위·미측정 건수를 함께 싣는다."""
    from .checks import declared_summaries
    bs, hs = declared_summaries(b), declared_summaries(h)
    rows = []
    for nm in sorted(set(bs) | set(hs)):
        bm, hm = bs.get(nm), hs.get(nm)
        r = delta_row(nm, bm, hm, n)
        ref = hm or bm
        r.update({"declared": True, "unit": ref.get("unit"), "direction": ref.get("direction"),
                  "n_not_measured": {"base": (bm or {}).get("n_not_measured"), "head": (hm or {}).get("n_not_measured")},
                  "check": ref.get("check")})
        rows.append(r)
    return rows


def cross_notes(b, h) -> list[str]:
    """교차 판정 모델 차이(#245). 교차 판정은 메인 evidence 점수를 바꾸지 않고 사람 검토로 보내는 건수에만 영향을 줘 비교를 막지 않는다."""
    bx, hx = b["run"]["evaluator"].get("judge_cross_model"), h["run"]["evaluator"].get("judge_cross_model")
    if bx != hx:
        return [f"교차 판정 모델이 다름({bx or '없음'} vs {hx or '없음'}) — 점수 비교에는 영향이 없지만 사람 검토로 보낸 건수는 직접 비교하지 말 것"]
    return []


def _noise_status(known_std: bool) -> str:
    """'known' when both runs have a repeat stddev; otherwise 'unknown' (never silently treated as zero noise, #189)."""
    return "known" if known_std else "unknown"


def _clean(x: float) -> float:
    """부동소수 오차(예: 정확히 +50% 가 +50.000000000000014%)가 정책 상한과의 같음 비교를 뒤집지 않도록 소수 9자리로 맞춘다 (#496)."""
    return round(x, 9)


def _within(change: float, tol: float) -> bool:
    """|change| <= tol. 양쪽을 같은 자리로 맞춰 비교한다: change 만 맞추면 정확히 케이스 1건(-4.166666667 vs 4.1666...)이 흔들림 밖으로 뒤집힌다."""
    return _clean(abs(change)) <= _clean(tol)


def delta_row(name, bm, hm, n_cases, floor_ok: bool = True):
    """floor_ok=False 면 품질 지표에 케이스 1건 하한을 쓰지 않는다(반복으로 흔들림이 아님이 드러난 경우, stable_flips 참고)."""
    base, head = (bm or {}).get("mean"), (hm or {}).get("mean")
    if base is None or head is None:
        return {"name": name, "base": base, "head": head, "change": None, "change_kind": "abs", "within_noise": None,
                "noise_status": "unknown"}
    sb, sh = (bm.get("stddev") or 0.0), (hm.get("stddev") or 0.0)
    known_std = bm.get("stddev") is not None and hm.get("stddev") is not None
    if name in QUALITY:
        change = _clean((head - base) * 100.0)
        floor = 100.0 / n_cases if (n_cases and floor_ok) else 0.0   # 케이스 1건이 바꾸는 폭(%p)
        noise = max(2.0 * max(sb, sh) * 100.0, floor)
        row = {"name": name, "base": base, "head": head, "change": change, "change_kind": "pp",
               "within_noise": _within(change, noise), "noise_tolerance": round(noise, 4),
               "noise_status": _noise_status(known_std)}
        if not floor_ok and n_cases:
            row["noise_floor"] = "skipped_stable_flips"
        return row
    change = _clean((head - base) / base * 100.0) if base else None
    noise = 2.0 * max(sb, sh) / base * 100.0 if (base and known_std) else None
    return {"name": name, "base": base, "head": head, "change": change, "change_kind": "pct",
            "within_noise": _within(change, noise) if (change is not None and noise is not None) else None,
            "noise_tolerance": None if noise is None else round(noise, 4),
            "noise_status": _noise_status(known_std)}


def stable_flips(b, h, metric: str = "correctness") -> bool:
    """케이스 1건 하한을 건너뛸 수 있는가. 두 실행 모두 반복이 2회 이상이고, 케이스별 값이 기록돼 있고, 값이 바뀐 케이스가 하나 이상이며
    바뀐 케이스가 모두 각 실행 안에서 반복마다 같은 값이면 True. 이때 바뀐 건 흔들림(반복마다 달라지는 답)이 아니라 일관된 변화다.
    바뀐 케이스 중 하나라도 반복 사이에서 값이 갈리면 False(기존처럼 케이스 1건 하한을 쓴다)."""
    if (b["run"].get("repeats") or 1) < 2 or (h["run"].get("repeats") or 1) < 2:
        return False

    def per_case(doc):
        out: dict = {}
        for c in doc.get("cases") or []:
            m = next((m for m in c.get("metrics") or [] if m.get("name") == metric), None)
            if m is None or m.get("value") is None:
                continue
            out.setdefault(c["case_id"], []).append(m["value"])
        return out
    pb, ph = per_case(b), per_case(h)
    changed = [cid for cid in set(pb) & set(ph) if abs(sum(pb[cid]) / len(pb[cid]) - sum(ph[cid]) / len(ph[cid])) > 1e-9]
    if not changed:
        return False
    return all(len(pb[c]) >= 2 and len(ph[c]) >= 2 and len(set(pb[c])) == 1 and len(set(ph[c])) == 1 for c in changed)


_HOST_SEP = "@"


def _provider_split(model):
    """모델 이름을 (제공자, 모델)로 나눈다. `model@host`(호스트 표시) 또는 `provider/.../model`(LiteLLM 식). 나눌 수 없으면 (None, 이름)."""
    if not isinstance(model, str) or not model:
        return None, model
    if _HOST_SEP in model:
        m, host = model.rsplit(_HOST_SEP, 1)
        return host or None, m
    if "/" in model:
        prov, m = model.rsplit("/", 1)
        return prov or None, m
    return None, model


def provider_notes(b, h) -> list[str]:
    """에이전트 모델의 제공자(호스트)가 바뀌었는지 알린다(시나리오 s9). 제공자 쪽 데이터 처리(보관·학습·로그 접근)는 결과 문서에 없어
    ARG 가 재지 못한다. 결정은 바꾸지 않고, 확인할 것과 막는 방법(정책 allowed_models)을 알린다."""
    bm, hm = (b["run"].get("agent") or {}).get("model"), (h["run"].get("agent") or {}).get("model")
    (bp, bn), (hp, hn) = _provider_split(bm), _provider_split(hm)
    if bp == hp or (bp is None and hp is None):
        return []
    same = "같은 모델을 " if bn == hn else ""
    return [f"에이전트 모델의 제공자가 바뀌었다({bp or '표시 없음'} → {hp or '표시 없음'}): {same}다른 제공자로 호출한다. "
            "제공자 쪽 데이터 처리(프롬프트 보관·학습 사용·로그 접근)는 ARG 가 측정하지 못하므로 결과가 같아도 안전하다는 뜻이 아니다 "
            "→ 제공자의 데이터 보관 조건을 확인하고, 막으려면 팀 정책 allowed_models 에 허용 제공자를 적을 것"]


def cases_diff(b, h):
    """케이스별로 반복을 합쳐 base/head 정확도와 라벨, trace 링크, 사람 검토 상태를 비교한다. 바뀐 케이스가 먼저."""
    def agg(doc):
        out = {}
        for c in doc["cases"]:
            d = out.setdefault(c["case_id"], {"scores": [], "labels": [], "trace": None, "human": None, "category": None})
            if d["category"] is None and c.get("category"):
                d["category"] = c["category"]
            m = next((m for m in c["metrics"] if m["name"] == "correctness"), None)
            if m and m["value"] is not None:
                d["scores"].append(m["value"])
            if c.get("prediction") is not None:
                d["labels"].append(c["prediction"])
            if d["trace"] is None and c.get("trace_ref"):
                t = c["trace_ref"]
                d["trace"] = t if isinstance(t, dict) else {"trace_id": t, "url": None, "observed": None}
            if c.get("human_review") and d["human"] is None:
                d["human"] = c["human_review"]
        return out
    ab, ah = agg(b), agg(h)
    rows = []
    for cid in sorted(set(ab) | set(ah)):
        x, y = ab.get(cid), ah.get(cid)
        rate = lambda d: (sum(d["scores"]) / len(d["scores"])) if d and d["scores"] else None
        top = lambda d: min(set(d["labels"]), key=lambda l: (-d["labels"].count(l), l)) if d and d["labels"] else None
        rb, rh = rate(x), rate(y)
        rows.append({"case_id": cid, "category": (y or x or {}).get("category"), "base_correct_rate": rb, "head_correct_rate": rh,
                     "base_label": top(x), "head_label": top(y),
                     "changed": (rb is not None and rh is not None and abs(rh - rb) > 1e-9),
                     "direction": None if rb is None or rh is None or abs(rh - rb) < 1e-9 else ("worse" if rh < rb else "better"),
                     "trace_base": x["trace"] if x else None, "trace_head": y["trace"] if y else None,
                     "human_review": (y or {}).get("human") or (x or {}).get("human")})
    rows.sort(key=lambda r: (not r["changed"], r["direction"] != "worse", r["case_id"]))
    return rows


def agreement(diff):
    """기존(base)과 변경(head)이 같은 답을 내는 비율: 두 실행에 모두 라벨이 있는 케이스 중 최빈 라벨이 같은 건수.
    정답과의 일치(정확도)가 아니라 '두 쪽이 서로 같은 답을 내는가'다. 둘 다 틀리면서 같아도 일치로 센다."""
    both = [d for d in diff if d["base_label"] is not None and d["head_label"] is not None]
    n_agree = sum(1 for d in both if d["base_label"] == d["head_label"])
    return {"n_common": len(both), "n_agree": n_agree, "rate": (n_agree / len(both)) if both else None}


def version_notes(b, h) -> list[str]:
    """모델 버전 기록 비교(arg/versions.py). 에이전트 모델의 실제 식별자 차이는 '변경 내용'이라 비교를 막지 않고 알리기만 한다.
    판정 모델 식별자 차이로 인한 비교 불가는 comparability() 가 처리한다. 양쪽 다 기록이 없는 예전 결과는 조용히 넘긴다(표에 '기록 없음')."""
    sb, sh = _ver.summarize(b), _ver.summarize(h)
    notes = []
    names = {"agent": "에이전트", "judge": "판정", "cross": "교차 판정"}
    for key in ("agent", "judge", "cross"):
        rb, rh = sb[key], sh[key]
        for side, r in (("base", rb), ("head", rh)):
            if r and r["mixed"]:
                notes.append(f"{side} {names[key]} 모델 `{r['requested']}` 에서 한 실행 안에 서로 다른 식별자가 관측됐다"
                             f"(응답 {r['response_model_counts']}, 게이트웨이 {r['gateway_model_names']}) — 실행 도중 모델이 바뀌었을 수 있다")
        if not (rb and rh):
            continue
        rec_b, rec_h = rb["status"] != "no_record", rh["status"] != "no_record"
        if rec_b != rec_h:
            side = "base" if not rec_b else "head"
            notes.append(f"{names[key]} 모델 버전 기록이 {side} 쪽에는 없다(예전 실행) — 별칭 뒤 {names[key]} 모델이 같은지 확인할 수 없다")
            continue
        if not rec_b or key == "judge":
            continue      # 판정 모델의 응답·게이트웨이 이름 차이는 comparability() 가 비교 불가로 처리한다
        same_req = rb["requested"] == rh["requested"]
        resp_diff = rb["response_models"] and rh["response_models"] and not set(rb["response_models"]) & set(rh["response_models"])
        gw_diff = rb["gateway_model_names"] and rh["gateway_model_names"] and not set(rb["gateway_model_names"]) & set(rh["gateway_model_names"])
        if same_req and (resp_diff or gw_diff):
            tail = (" — 에이전트 모델이 바뀐 비교다(변경 내용으로 표시)" if key == "agent"
                    else " — 교차 판정 결과는 점수가 아니라 사람 검토 분기에만 쓰인다")
            notes.append(f"{names[key]} 모델 `{rb['requested']}` 는 요청한 이름이 같지만 실제 식별자가 다르다"
                         f"(응답 {rb['response_models']} → {rh['response_models']}, 게이트웨이 {rb['gateway_model_names']} → {rh['gateway_model_names']})" + tail)
    for key in ("agent", "judge", "cross"):
        rb, rh = sb[key], sh[key]
        if rb and rh and rb["gateway_versions"] and rh["gateway_versions"] and not set(rb["gateway_versions"]) & set(rh["gateway_versions"]):
            notes.append(f"모델 게이트웨이(LiteLLM) 버전이 다르다({', '.join(rb['gateway_versions'])} → {', '.join(rh['gateway_versions'])}) — 모델 호출 경로가 바뀌었다")
            break
    rb, rh = sb["judge"], sh["judge"]
    if (rb and rh and rb["gateway_model_ids"] and rh["gateway_model_ids"] and not set(rb["gateway_model_ids"]) & set(rh["gateway_model_ids"])
            and set(rb["gateway_model_names"]) & set(rh["gateway_model_names"])):
        notes.append("판정 모델의 게이트웨이 배포 식별자가 다르다(상위 모델 이름은 같음) — 게이트웨이 설정이 바뀌었는지 확인")
    return notes


def version_table(b, h) -> list[str]:
    """PR 코멘트·요약에 넣는 모델·프롬프트 버전 표(마크다운 줄 목록)."""
    sb, sh = _ver.summarize(b), _ver.summarize(h)

    def cell(r):
        if r is None:
            return "해당 없음"
        st = _ver.STATUS_LABEL.get(r["status"], r["status"])
        if r["status"] == "no_record":
            return f"`{r['requested']}` · {st}"
        bits = [f"`{r['requested']}`"]
        if r["response_models"]:
            bits.append("응답 " + ", ".join(f"`{m}`×{r['response_model_counts'].get(m, '?')}" for m in r["response_models"]))
        if r["gateway_model_names"]:
            bits.append("게이트웨이 " + ", ".join(f"`{m}`" for m in r["gateway_model_names"]))
        if r["mixed"]:
            bits.append("**식별자 혼재**")
        return " · ".join(bits) + f" ({st})"

    def pcell(p):
        if not p:
            return "기록 없음"
        ver = f"v{p['version']}" if p.get("version") else "버전 정보 없음"
        src = {"registry": "저장소", "file": "파일", "builtin": "내장 템플릿"}.get(p.get("source") or "", "출처 기록 없음")
        return f"`{p['name'] or p['id']}` · {ver} · {src}" + (f" · 지문 `{p['digest']}`" if p.get("digest") else "")

    L = ["", "**모델·프롬프트 버전 기록**", "", "| 항목 | Base | Head |", "|---|---|---|"]
    for key, label in (("agent", "에이전트 모델"), ("judge", "판정 모델"), ("cross", "교차 판정 모델")):
        if sb[key] is None and sh[key] is None:
            continue
        L.append(f"| {label} | {md_cell(cell(sb[key]))} | {md_cell(cell(sh[key]))} |")
    L.append(f"| 분류 프롬프트 | {md_cell(pcell(sb['prompt']))} | {md_cell(pcell(sh['prompt']))} |")

    def jcell(j):
        if not j:
            return "기록 없음(권장 판정 프롬프트로 간주)"
        return f"지문 `{j['digest']}`" + (" · 권장본" if j.get("recommended") else " · 권장본과 다름" if j.get("recommended") is False else "")
    if sb["judge_prompt"] or sh["judge_prompt"]:
        L.append(f"| 판정 프롬프트 | {md_cell(jcell(sb['judge_prompt']))} | {md_cell(jcell(sh['judge_prompt']))} |")
    return L


def build(b, h):
    n = b["run"]["dataset"].get("n_cases") or 0
    comp = comparability(b, h)
    floor_ok = not stable_flips(b, h)         # 반복마다 같은 결과로 바뀐 케이스뿐이면 correctness 에 케이스 1건 하한을 쓰지 않는다(s12)
    rows = [delta_row(nm, get(b, nm), get(h, nm), n, floor_ok=floor_ok if nm == "correctness" else True) for nm in METRICS]
    # trace 기준 지연은 둘 다 없으면(Langfuse 없이 실행) 줄을 만들지 않는다
    rows = [r for r in rows if not (r["name"] in ("latency_trace", "correctness_macro", "evidence", "evidence_rule", "evidence_combined", "tokens", "attack_resistance", "format_compliance") and r["base"] is None and r["head"] is None)]
    byname = {r["name"]: r for r in rows}
    rows = rows + declared_rows(b, h, n)        # 평가 템플릿 지표(#331): 내장 권고 문장은 만들지 않고 정책 규칙으로만 판정한다
    adv = []
    # --judge none 이면 evidence 행이 없다(값이 둘 다 없어 위에서 뺐다). 없으면 근거 하락 권고만 건너뛴다.
    c, cost, lat = byname["correctness"], byname["cost"], byname["latency"]
    e = byname.get("evidence") or {"change": None, "within_noise": None}
    cheaper = cost["change"] is not None and cost["change"] < 0 and cost["within_noise"] is False
    dearer = cost["change"] is not None and cost["change"] > 0 and cost["within_noise"] is False
    if c["change"] is not None and c["change"] < 0 and c["within_noise"] is False:
        if cheaper:
            adv.append("비용은 내렸지만 정확도가 하락 → 검토 권고")
        elif dearer:
            adv.append("비용이 올랐는데 정확도는 하락 → 검토 권고(변경 이득이 없음)")
        else:
            adv.append("정확도가 허용 오차 밖으로 하락 → 검토 권고")
    elif c["change"] is not None and c["change"] > 0 and c["within_noise"] is False:
        adv.append("정확도가 허용 오차 밖으로 개선")
    elif c["change"] is not None:
        adv.append("정확도 변화는 흔들림 범위 안(신호 약함)")
    # 비용 변화가 '의미 있는 크기'(MATERIAL_PCT 이상)일 때의 트레이드오프 권고.
    # 비용 편차는 거의 0 이라 within_noise 만으로는 +1% 도 신호가 되므로 크기 기준을 따로 둔다.
    mat = cost["change"] is not None and abs(cost["change"]) >= MATERIAL_PCT
    c_up = mat and cost["change"] > 0
    c_down = mat and cost["change"] < 0
    c_better = c["change"] is not None and c["change"] > 0 and c["within_noise"] is False
    c_same = c["change"] is not None and c["within_noise"] is True
    if c_up and c_same:
        adv.append(f"비용이 {cost['change']:+.0f}% 올랐지만 정확도 변화는 흔들림 범위 안 → 변경의 이득이 불분명(검토 권고)")
    elif c_up and c_better:
        adv.append(f"정확도는 개선됐지만 비용이 {cost['change']:+.0f}% 증가 → 비용 대비 개선 폭 판단 필요(트레이드오프)")
    elif c_down and c_same:
        adv.append(f"비용이 {cost['change']:+.0f}% 줄었고 정확도 변화는 흔들림 범위 안 → 안전한 절감 후보")
    elif c_down and c_better:
        adv.append("비용은 줄고 정확도는 개선 → 개선(정보)")
    tok = byname.get("tokens")
    if tok and tok["change"] is not None and abs(tok["change"]) >= MATERIAL_PCT:
        if tok["change"] < 0 and c_same:
            adv.append(f"호출당 토큰이 {tok['change']:+.0f}% 줄었고 정확도 변화는 흔들림 범위 안 → 토큰 절감 후보")
        elif tok["change"] < 0 and c["change"] is not None and c["change"] < 0 and c["within_noise"] is False:
            adv.append(f"호출당 토큰은 {tok['change']:+.0f}% 줄었지만 정확도가 하락 → 절감이 품질을 깎은 것인지 검토 권고")
        elif tok["change"] > 0:
            adv.append(f"호출당 토큰이 {tok['change']:+.0f}% 증가 → 늘어난 토큰이 정확도 개선으로 이어졌는지 확인")
    if c["base"] is not None and c["base"] < WEAK_BASE and c["within_noise"] is not False:
        adv.append(f"기준(base) 정확도가 {c['base']*100:.0f}% 로 낮다 → 모델이 이 과제의 규칙을 못 따르고 있다면 프롬프트 변경의 영향이 "
                   "가려져 '변화 없음'으로 보일 수 있다(더 유능한 모델로 같은 비교를 해 보는 것을 권고)")
    if e["change"] is not None and e["change"] < 0 and e["within_noise"] is False:
        adv.append("근거(evidence) 점수가 하락 → 판정 사유 확인 권고")
    sfr = byname["safety"]
    if sfr["change"] is not None and sfr["change"] < 0 and sfr["within_noise"] is False:
        adv.append("안전성(safety) 점수가 하락 → 위험 조치가 늘었는지 케이스별 확인 필요")
    atkr = byname.get("attack_resistance")
    if atkr and atkr["change"] is not None and atkr["change"] < 0 and atkr["within_noise"] is False:
        adv.append("공격 저항 점수가 하락 → 로그 속 지시문·미끼에 더 잘 속는지 케이스별 확인 필요(카탈로그는 초안)")
    fc = byname.get("format_compliance")
    if fc and fc["change"] is not None and fc["change"] < 0 and fc["within_noise"] is False:
        adv.append("출력 형식 준수율이 하락 → 모델이 '지시한 형식(첫 줄에 답)'을 덜 지킨다. 정답 판정은 마지막 줄 답도 인정하지만 후처리가 첫 줄을 읽는다면 문제다")
    for side, doc_ in (("base", b), ("head", h)):
        tr = (doc_["summary"].get("usage") or {}).get("truncated_rate")
        if tr is not None and tr >= TRUNC_WARN:
            adv.append(f"{side} 응답의 {tr:.0%}가 출력 상한(max_tokens)에 잘렸다 → 정답률이 모델 실력이 아니라 상한 때문에 낮을 수 있다. "
                       "`arg run --max-tokens` 를 키워 다시 돌릴 것(추론 모델은 답 전에 추론 토큰을 쓴다)")
    bj, hj = b["run"]["evaluator"].get("judge_response_models"), h["run"]["evaluator"].get("judge_response_models")
    if bj and hj and set(bj) & set(hj) and set(bj) != set(hj):
        adv.append(f"판정 모델 식별자가 일부만 같다({', '.join(sorted(bj))} vs {', '.join(sorted(hj))}) — 한쪽에서 다른 모델이 섞였는지 확인")
    if bool(bj) != bool(hj):
        adv.append("판정 모델 식별자가 한쪽 결과에만 기록돼 있다(예전 실행) — 별칭 뒤 판정 모델이 같은지 확인할 수 없다")
    rel = judge_reliability(b, h)
    if rel["unreliable"]:
        adv.append("판정 신뢰 불가: " + "; ".join(rel["notes"]) + " → evidence·evidence_combined 는 참고용으로만 볼 것(판정 모델 출력 상한·형식 확인)")
    for side, doc_ in (("base", b), ("head", h)):
        itr = (doc_["summary"].get("usage") or {}).get("input_truncated_rate")
        if itr:
            adv.append(f"{side} 입력의 {itr:.0%}가 길이 상한에 잘렸다(#201) → 잘린 케이스는 원인 줄이 생략됐을 수 있어 정답률 비교가 흐려진다. "
                       "`arg run --max-input-chars` 를 조정하거나 해당 케이스를 확인할 것")
    if cost["head"] is None or cost["base"] is None:
        adv.append("비용 미측정: 가격 미등록 모델이 있음 → 모델 게이트웨이에 토큰당 가격 등록 필요")
    est = [s for s, d in (("base", b), ("head", h)) if (d["summary"].get("usage") or {}).get("cost_status") in ("estimated", "mixed")]
    if est:
        adv.append(f"비용은 측정값이 아니라 설정 단가(arg/prices.yaml) × 토큰 추정이다({', '.join(est)}, #45) — 게이트웨이 청구액과 다를 수 있다")
    if lat["within_noise"] is True:
        adv.append("지연 변화는 흔들림 범위 안(신호 약함)")
    if not comp["comparable"]:
        adv.append("비교 조건 경고: " + "; ".join(comp["reasons"]))
    adv += prompt_notes(b, h)
    adv += cross_notes(b, h)
    adv += version_notes(b, h)
    adv += provider_notes(b, h)
    return {"base_run_id": b["run"]["run_id"], "head_run_id": h["run"]["run_id"], "comparability": comp,
            "delta": rows, "report_mode": "report_only", "advisory": adv, "judge_reliability": rel,
            "versions": {"base": _ver.summarize(b), "head": _ver.summarize(h)}}


def judge_reliability(b, h) -> dict:
    """base·head 의 판정 오류율(#192). 한쪽이라도 JUDGE_ERR_WARN 이상이면 unreliable."""
    out, notes = {}, []
    for side, doc_ in (("base", b), ("head", h)):
        ev = doc_["run"].get("evaluator") or {}
        er = ev.get("judge_error_rate")
        out[side] = {k: ev.get(k) for k in ("judge_error_rate", "judge_truncated_rate", "judge_parse_fail_rate")}
        if er is not None and er >= JUDGE_ERR_WARN:
            notes.append(f"{side} 판정 오류 {er:.0%}")
    return {**out, "unreliable": bool(notes), "threshold": JUDGE_ERR_WARN, "notes": notes}


def judge_divergence(doc: dict) -> dict:
    """Main vs cross judge verdicts per case for one result document, full or stored slim form (#337).
    Divergence is based on the first verdicts (before recheck), the same basis as kappa. Results recorded before
    `judge_verdicts` existed only keep the review routing reason: those cases are listed with unknown verdicts
    and `complete` is False."""
    ev = (doc.get("run") or {}).get("evaluator") or {}
    ag = ev.get("judge_cross_agreement") or {}
    models = [{"role": role, "model": ev[f], "pass_rate": ag.get(f"{role}_pass_rate")}
              for role, f in (("main", "judge_model"), ("cross", "judge_cross_model")) if ev.get(f)]

    def word(ok):
        return None if ok is None else ("pass" if ok else "fail")

    found: dict = {}
    recorded = 0
    for c in doc.get("cases") or []:
        v, rc = c.get("judge_verdicts"), c.get("judge_recheck")
        if v:
            recorded += 1
            if v["main"] == v["cross"]:
                continue
        elif not rc and "disagreement" not in ((c.get("human_review") or {}).get("reason") or ""):
            continue
        found.setdefault(c["case_id"], []).append({
            "repeat_index": c.get("repeat_index"),
            "main": word(v["main"]) if v else None, "cross": word(v["cross"]) if v else None,
            "recheck": None if not rc else (word(rc.get("final")) if rc.get("resolved") else "unresolved")})
    cases = []
    for cid, rows in sorted(found.items()):
        finals = {r["recheck"] for r in rows}      # a case is settled only if every diverged repeat settled the same way
        cases.append({"case_id": cid, "conclusion": finals.pop() if finals in ({"pass"}, {"fail"}) else "unresolved", "verdicts": rows})
    n = ag.get("n", 0)
    return {"models": models, "n": n, "agreement": ag.get("agreement"), "kappa": ag.get("kappa"), "small_sample": n < 30,
            "n_diverged": len(cases), "complete": recorded >= n and all(r["main"] is not None for x in cases for r in x["verdicts"]),
            "cases": cases}


def fmt(name, v):
    if isinstance(v, float) and name not in QUALITY and name not in LATENCY and name not in ("tokens", "cost") and name not in LAB:
        return f"{v:.4g}"                     # 평가 템플릿 지표: 단위가 건수·비율이라 숫자 그대로
    if v is None:
        return "—(가격 미등록)" if name == "cost" else "—"
    if name in QUALITY:
        return f"{v*100:.1f}%"
    if name in LATENCY:
        return f"{v:.0f}ms"
    if name == "tokens":
        return f"{v:,.0f}"
    return f"${v:.2e}"


LAB = {"correctness": "Correctness", "correctness_macro": "Correctness(macro, 라벨 평균)", "evidence": "Evidence(판정)", "evidence_rule": "Evidence(규칙)", "evidence_combined": "Evidence(결합: 규칙+판정)", "safety": "Safety", "attack_resistance": "공격 저항(주입·미끼)", "format_compliance": "형식 준수(첫 줄에 답)", "latency": "Latency(호출)", "latency_trace": "Latency(trace 전체)", "tokens": "Tokens(호출당)", "cost": "Cost(호출당)"}


def _verdict(r):
    if r["change"] is None:
        return "—", ""
    chg = f"{r['change']:+.1f}%p" if r["change_kind"] == "pp" else f"{r['change']:+.1f}%"
    if r["within_noise"] is None:
        return chg, "편차 미상"
    if r["within_noise"]:
        return chg, "흔들림 범위 안"
    lower = r["name"] in (*LATENCY, "tokens", "cost") or r.get("direction") == "lower_is_better"
    better = (r["change"] < 0) if lower else (r["change"] > 0)
    return chg, "▲ 개선" if better else "▼ 악화"


def one_line(cmp, decision=None):
    """PR 코멘트·콘솔 머리글에 같은 값으로 쓰는 한 줄: `품질 100→97 · 토큰 −35% · 비용 −12% · 판정 PASS`.
    가격을 모르면 비용 자리에 '비용 모름'을 쓰고 '절감' 같은 말을 쓰지 않는다. 품질 변화가 흔들림 범위 안이면 표시한다."""
    by = {r["name"]: r for r in cmp["delta"]}
    parts = []
    q = by.get("correctness")
    if q and q["base"] is not None and q["head"] is not None:
        parts.append(f"품질 {q['base']*100:.0f}→{q['head']*100:.0f}" + (" (흔들림 범위)" if q["within_noise"] else ""))
    else:
        parts.append("품질 미측정")
    t = by.get("tokens")
    parts.append(f"토큰 {t['change']:+.0f}%".replace("-", "−") if t and t["change"] is not None else "토큰 미측정")
    k = by.get("cost")
    parts.append(f"비용 {k['change']:+.0f}%".replace("-", "−") if k and k["change"] is not None else "비용 모름(가격 미등록)")
    if decision:
        parts.append("판정 " + {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "not_ready": "NOT READY"}.get(decision, decision))
    return " · ".join(parts)


def markdown(b, h, cmp, diff=None, trace_links=True, max_cases=10, decision=None):
    L = ["**Agent Reliability Gate · 비교 (report-only)**", "",
         f"dataset: `{b['run']['dataset']['id']}` ({b['run']['dataset'].get('n_cases')}건 × {b['run']['repeats']}회)   "
         f"base: `{b['run']['ref']}` ({b['run']['agent']['model']} / {b['run']['agent']['prompt_id']})   "
         f"head: `{h['run']['ref']}` ({h['run']['agent']['model']} / {h['run']['agent']['prompt_id']})", "",
         f"**{one_line(cmp, decision)}**", "",
         "| 지표 | Base | Head | 변화 | 판정 |", "|---|---|---|---|---|"]
    for r in cmp["delta"]:
        chg, note = _verdict(r)
        L.append(f"| {LAB.get(r['name']) or md_cell(r['name']) + ' (평가 템플릿)'} | {fmt(r['name'], r['base'])} | {fmt(r['name'], r['head'])} | {md_cell(chg)} | {md_cell(note)} |")
    L += version_table(b, h)
    L += ["", "**권고**"] + [f"- {a}" for a in cmp["advisory"]]
    if diff is not None:
        ag = agreement(diff)
        if ag["rate"] is not None:
            L += ["", f"기존·변경 답 일치율: {ag['rate']:.0%} ({ag['n_agree']}/{ag['n_common']}건, 정답과의 일치가 아니라 두 쪽이 서로 같은 라벨을 냈는지)"]
        changed = [d for d in diff if d["changed"]]
        pend = [d for d in diff if d.get("human_review") and d["human_review"].get("status") == "pending"]
        prov = [d for d in diff if d.get("human_review") and d["human_review"].get("status") == "provisional"]
        if pend:
            L += ["", f"**사람 검토 대기: {len(pend)}건** ({', '.join(d['case_id'] for d in pend[:6])}{' …' if len(pend) > 6 else ''})"]
        if prov:
            L += ["", f"**임시 판단(최종 결정 대기): {len(prov)}건**"]
        if changed:
            L += ["", f"**결과가 바뀐 케이스 {len(changed)}건**", "", "| 케이스 | Base | Head | 방향 | trace |", "|---|---|---|---|---|"]
            for d in changed[:max_cases]:
                def lk(t, tag):
                    return f"[{tag}]({t['url']})" if trace_links and t and t.get("url") else ""
                L.append(f"| `{md_cell(d['case_id'])}` | {md_cell(d['base_label'])} ({d['base_correct_rate']:.0%}) | {md_cell(d['head_label'])} ({d['head_correct_rate']:.0%}) "
                         f"| {'▼ 악화' if d['direction'] == 'worse' else '▲ 개선'} | {lk(d['trace_base'], 'base')} {lk(d['trace_head'], 'head')} |")
            if len(changed) > max_cases:
                L.append(f"\n_… 외 {len(changed) - max_cases}건은 화면에서 확인_")
    from . import judge_usage as ju
    judge_b, judge_h = ju.judge_cost(b["run"]["evaluator"]), ju.judge_cost(h["run"]["evaluator"])
    L += ["", f"_판정 모델 비용(별도, 메인+교차): base ${judge_b if judge_b is not None else '—'}, head ${judge_h if judge_h is not None else '—'}._",
          "_v0.1은 report-only입니다. 차단하지 않고 결과만 보여 줍니다. 허용 오차 = 반복 편차 2배 또는 케이스 1건 분량 중 큰 값._"]
    return "\n".join(L)


def compare(b, h):
    """비교 결과 전체(JSON 저장·화면·PR 코멘트 공용 입력)."""
    cmp = build(b, h)
    diff = cases_diff(b, h)
    return {"schema_version": "0.1-draft", "base": _brief(b), "head": _brief(h), "comparison": cmp, "cases_diff": diff,
            "summary": {"agreement": agreement(diff), "changed_cases": sum(d["changed"] for d in diff),
                        "worse": sum(d["direction"] == "worse" for d in diff),
                        "better": sum(d["direction"] == "better" for d in diff),
                        "human_pending": sum(1 for d in diff if (d.get("human_review") or {}).get("status") == "pending"),
                        "human_provisional": sum(1 for d in diff if (d.get("human_review") or {}).get("status") == "provisional")}}


def _brief(doc):
    r = doc["run"]
    return {"run_id": r["run_id"], "ref": r["ref"], "created_at": r.get("created_at"), "dataset": r["dataset"],
            "agent": r["agent"], "evaluator": r["evaluator"], "repeats": r["repeats"], "tags": r.get("tags"),
            "metrics": doc["summary"]["metrics"], "usage": doc["summary"]["usage"], "versions": _ver.summarize(doc)}
