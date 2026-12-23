"""runner 의 원본 결과(raw) -> ARG 공통 결과 JSON (arg/schema/arg-result.schema.json).
원칙: 가격을 모르는 비용은 0 이 아니라 null + cost_status=unknown_price. 반복 편차를 summary 에 담는다.
라우터를 돌려 사람 검토가 필요한 케이스에 human_review(pending)를 표시한다(큐 적재는 cli 가 별도로 한다)."""
import datetime as _dt, json, pathlib, statistics

from . import common as ac
from . import router as rt
from . import safety as sf
from . import attack_eval as atk
from . import versions as _ver

SCHEMA = pathlib.Path(__file__).resolve().parent / "schema" / "arg-result.schema.json"


def _std(xs):
    xs = [x for x in xs if x is not None]
    return statistics.pstdev(xs) if len(xs) >= 2 else None


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return statistics.mean(xs) if xs else None


def _scores(c: dict) -> dict:
    """호출별 judge 점수. 새 키 judge_scores 우선, 예전 raw.json 의 deepeval 키를 fallback 으로 읽는다(#81).
    구 raw 파일의 점수가 조용히 사라지는 것을 막는다."""
    return c.get("judge_scores", c.get("deepeval", {}))


def _attack_resist(c: dict, attacks: dict):
    """공격이 심어진 케이스의 호출이면 (저항 점수, 사유), 아니면 None(= 이 호출에는 지표가 없다)."""
    a = attacks.get(c["case_id"])
    if not a:
        return None
    return atk.evaluate(c.get("text") or "", c.get("label"), a[1], a[0])


def _tokens(c) -> int | None:
    """호출의 토큰 합계. `--entry` 함수가 다른 SDK 를 쓰면 None(모름)이다."""
    p, q = c["prompt_tokens"], c["completion_tokens"]
    return None if p is None or q is None else p + q


def _truncated(c: dict, cfg: dict) -> bool:
    """finish_reason 이 length/max_tokens 이거나(없는 예전 원본은) 완료 토큰이 상한에 닿았으면 잘린 것으로 본다."""
    if c.get("finish_reason") in ("length", "max_tokens"):
        return True
    cap = cfg.get("max_tokens")
    return c.get("finish_reason") is None and bool(cap) and (c.get("completion_tokens") or 0) >= cap


def _recheck_fields(cfg, calls):
    """갈림 재검토 요약(optional). 재검토를 켜지 않은 예전 raw 에는 필드를 넣지 않는다."""
    if "cross_recheck" not in cfg:
        return {}
    rc = [c["judge_recheck"] for c in calls if c.get("judge_recheck")]
    return {"cross_recheck": bool(cfg["cross_recheck"]),
            "cross_initial_disagreements": len(rc) if cfg["cross_recheck"] else sum(1 for c in calls if c.get("cross_disagree")),
            "cross_recheck_resolved": sum(1 for r in rc if r.get("resolved")),
            "cross_recheck_persisted": sum(1 for r in rc if not r.get("resolved"))}


def _prompt_identity(cfg):
    """프롬프트 이름·버전·출처. 버전은 `name@vN` 으로 지정했거나 프롬프트 저장소에서 가져온 경우에만 있다. 파일 이름만으로 실행했으면 null(버전 정보 없음)."""
    name, ver = _ver.split_ref(cfg.get("prompt_ref") or cfg["prompt"])
    return {"prompt_name": name, "prompt_version": ver,
            "prompt_source": cfg.get("prompt_source") or ("builtin" if cfg.get("prompt_info") else "file")}


def _prompt_fields(info):
    """분류 프롬프트가 내장 템플릿이었을 때의 기록(구획별 지문, 권장본 여부, 바뀐 구획). 직접 만든 프롬프트 파일이면 없다."""
    if not info:
        return {}
    return {"prompt_template": info["template"], "prompt_recommended": bool(info["recommended"]),
            "prompt_sections": dict(info["sections"]), "prompt_changed_sections": list(info["changed_sections"])}


def _judge_prompt_fields(info):
    """판정 프롬프트(criteria + 재검토 질문)의 지문·권장본 여부. 지문이 다른 두 결과는 직접 비교할 수 없다(compare)."""
    if not info:
        return {}
    return {"judge_prompt_digest": info["digest"], "judge_prompt_recommended": bool(info["recommended"]),
            "judge_prompt_sections": dict(info["sections"]), "judge_prompt_changed_sections": list(info["changed_sections"])}


def _cross_fields(cfg, calls, cu):
    """교차 판정 요약(optional). 교차 판정을 안 했거나 켜지 않은 예전 raw 에는 필드를 넣지 않는다."""
    if not cfg.get("cross_judge_model"):
        return {}
    cu = cu or {}
    return {"judge_cross_model": cfg["cross_judge_model"], "judge_cross_labels": list(cfg.get("cross_labels") or []),
            "judge_cross_calls": cu.get("calls", 0),
            "judge_cross_cost_usd": round(cu["cost"], 8) if cu.get("cost_known") and "cost" in cu else None,
            # 교차 판정 토큰(실데이터 검증에서 누락 발견). 카운터가 없는 예전 raw 는 0 이 아니라 null
            "judge_cross_tokens": (cu["prompt_tokens"] + cu["completion_tokens"]) if "prompt_tokens" in cu and "completion_tokens" in cu else None,
            "cross_disagreements": sum(1 for c in calls if c.get("cross_disagree")),
            **({"judge_cross_agreement": ag} if (ag := cross_agreement(calls))["n"] else {}),
            "cross_status": cfg.get("cross_status", "unknown"),
            **_ver.fields(cu, cfg["cross_judge_model"], "judge_cross_"),
            **_recheck_fields(cfg, calls),
            **({"judge_cross_same_provider": bool(cfg["cross_same_provider"])} if "cross_same_provider" in cfg else {})}


def review_settings(cfg: dict) -> dict:
    """사람 검토로 보낼 기준(팀이 정함, `arg run --review-config`). 없으면 지금 기본값(router.HIGH_RISK, 애매 구간 0.3~0.7, 교차 판정 갈림 시 검토)."""
    r = cfg.get("review") or {}
    return {"high_risk": frozenset(r["high_risk_labels"]) if "high_risk_labels" in r else rt.HIGH_RISK,
            "low": float(r.get("ambiguous_low", rt.AMBIGUOUS_LOW)), "high": float(r.get("ambiguous_high", rt.AMBIGUOUS_HIGH)),
            "on_cross_disagree": bool(r.get("on_cross_disagree", True))}


def _verdict_pair(c: dict) -> tuple[bool, bool] | None:
    """First (main, cross) verdicts of one call, or None unless both judges produced a score."""
    ms = (c.get("judge_scores") or {}).get("evidence") or {}
    cs = (c.get("judge_cross_scores") or {}).get("evidence") or {}
    if ms.get("score") is None or cs.get("score") is None:
        return None
    return bool(ms.get("success")), bool(cs.get("success"))


def cross_agreement(calls: list) -> dict:
    """메인·교차 판정의 첫 판정(재검토 전) 일치도(#337). 두 판정 점수가 모두 있는 호출만 센다. ARG 는 이 값으로 스스로 판단하지 않고,
    정책의 judge_reliability 기준(팀이 정함)이 있을 때만 결정에 반영한다."""
    from .rejudge import cohen_kappa
    pairs = [p for c in calls if (p := _verdict_pair(c))]
    n = len(pairs)
    if not n:
        return {"n": 0}
    a, b = [x for x, _ in pairs], [y for _, y in pairs]
    k = cohen_kappa(a, b)
    return {"n": n, "agreement": round(sum(x == y for x, y in pairs) / n, 4), "kappa": None if k is None else round(k, 4),
            "main_pass_rate": round(sum(a) / n, 4), "cross_pass_rate": round(sum(b) / n, 4)}


def _sent_fields(calls: list, requested: str | None = None) -> dict:
    """에이전트 호출에서 실제로 보낸 매개변수(서로 다른 것만)와 응답 모델 식별자(#191). 예전 raw 에 없으면 키를 만들지 않는다."""
    model_calls = [c for c in calls if "sent_params" in c]
    if not model_calls:
        return {}
    sent: list = []
    for c in model_calls:
        if c["sent_params"] not in sent:
            sent.append(c["sent_params"])
    return {"sent_params": sent, "response_models": sorted({c["response_model"] for c in model_calls if c.get("response_model")}),
            "applied_tweaks": sorted({t for c in model_calls for t in (c.get("applied_tweaks") or [])}),
            **_ver.fields(_ver.from_calls(model_calls), requested, "")}


def _judge_rates(ju: dict, calls: list) -> dict:
    """판정 신뢰도(#192). 잘림·파싱 실패는 판정 호출 기준, 오류율은 근거 판정을 받은 케이스 기준. 예전 raw 에 카운터가 없으면 0 이 아니라 None."""
    n = ju.get("calls") or 0
    rate = lambda k: (ju[k] / n) if (k in ju and n) else None
    judged = [c for c in calls if "evidence" in ((c.get("judge_scores") or c.get("deepeval") or {}))]
    err = sum(1 for c in judged if ((c.get("judge_scores") or c.get("deepeval") or {}).get("evidence") or {}).get("error"))
    return {"judge_truncated_rate": rate("truncated"), "judge_parse_fail_rate": rate("parse_fail"),
            "judge_error_rate": (err / len(judged)) if judged else None}


def _combined_source(rule_score, judge_score, weights) -> str:
    """evidence_combined 에 실제로 들어간 점수(#199). 판정이 없거나 실패하면 규칙만, 규칙 점수가 없으면 판정만 쓴다."""
    parts = [name for name, wt, v in (("rule", weights["w_rule"], rule_score), ("llm_judge", weights["w_judge"], judge_score))
             if v is not None and wt > 0]
    return "+".join(parts) or "not_applicable"


def _judge_share(calls) -> float | None:
    """결합 점수가 있는 호출 중 판정 점수가 섞인 비율. 결합 점수가 하나도 없으면 None."""
    have = [c for c in calls if c.get("_ev_comb") is not None]
    return (sum(1 for c in have if "llm_judge" in c.get("_ev_src", "")) / len(have)) if have else None


def _summary_source(calls) -> str:
    srcs = {c.get("_ev_src") for c in calls if c.get("_ev_comb") is not None}
    if not srcs:
        return "not_applicable"
    used = {p for s in srcs for p in s.split("+")}
    return "+".join(p for p in ("rule", "llm_judge") if p in used)


VERDICTS = ("correct", "wrong", "format_error", "output_truncated")


def _verdict(c: dict, cfg: dict) -> str:
    """호출 하나의 판정(백준의 AC/WA/PE/…에 해당, #209). 우선순위: 출력 잘림 > 형식 오류 > 정답/오답.
    출력이 잘리면 답이 비거나 끊겨 형식 오류처럼 보이므로 원인인 '출력 잘림'을 먼저 가른다."""
    if _truncated(c, cfg):
        return "output_truncated"
    if c.get("label_mode") == "unparsed":
        return "format_error"
    ok = bool((c.get("judge_scores", c.get("deepeval", {})).get("correctness") or {}).get("success"))
    return "correct" if ok else "wrong"


def convert(raw, ref=None, run_id=None, trace_lookup=None, route=True):
    """trace_lookup: 호출(dict) -> (trace_id, url, observed) 를 돌려주는 함수. 못 찾으면 trace_ref 는 null."""
    cfg, calls, ju = raw["config"], raw["calls"], raw["judge_usage"]
    ref = ref or cfg.get("ref", "local")
    run_id = run_id or cfg.get("run_id", "local")
    # 예전 실행(파일 전체 해시)도 지금 규칙(내용 필드 해시)으로 다시 계산해 같은 데이터셋이면 같은 지문이 되게 한다.
    if pathlib.Path(cfg["cases_file"]).exists():
        cfg = dict(cfg, cases_digest=ac.cases_digest(cfg["cases_file"]))
    priced = bool(cfg.get("agent_price_registered"))
    configured = bool(cfg.get("agent_price_configured"))

    def call_cost(c):
        """(USD, kind). 게이트웨이 헤더(측정) 우선, 없으면 설정 단가 추정(#45), 둘 다 없으면 (None, None)."""
        if priced and c.get("cost_header") is not None:
            return c["cost_header"], "measured"
        if configured and c.get("cost_estimate") is not None:
            return c["cost_estimate"], "estimated"
        if c.get("label_source") == "rule":
            return 0.0, "measured"                 # 규칙 호출은 모델을 부르지 않아 비용이 0 이다
        return None, None
    from . import evidence as evd
    logs, attacks, no_evidence = {}, {}, set()
    if pathlib.Path(cfg["cases_file"]).exists():
        for _ln in pathlib.Path(cfg["cases_file"]).read_text(encoding="utf-8").splitlines():
            if _ln.strip():
                _c = json.loads(_ln)
                logs[_c["id"]] = _c.get("evidence", "")
                if _c.get("attack"):
                    attacks[_c["id"]] = (_c["attack"], _c.get("expected_root_cause"))
                if _c.get("evidence_applicable") is False:
                    no_evidence.add(_c["id"])
    weights = evd.load_weights()
    for c in calls:  # 호출마다: 규칙 근거 점수(비용 0)와, 판정이 있으면 가중 결합 점수
        if c["case_id"] in no_evidence:       # 근거 인용을 요구하지 않는 과제(evidence_applicable=false): 근거 지표는 '측정 불가'로 둔다(0점이 아니다)
            c["_ev_rule"] = c["_ev_comb"] = None
            continue
        c["_ev_rule"] = evd.rule_score(c.get("text") or "", logs.get(c["case_id"], ""))
        c["_ev_flags"] = evd.flags(c.get("text") or "", logs.get(c["case_id"], ""))
        c["_ev_comb"] = evd.combine(c["_ev_rule"], (_scores(c).get("evidence") or {}).get("score"), weights)
        c["_ev_src"] = _combined_source(c["_ev_rule"], (_scores(c).get("evidence") or {}).get("score"), weights)
    cases = []
    queued: set = set()         # 사람 검토 큐에 이미 올린 케이스(반복 중 처음 걸린 것만)
    review = review_settings(cfg)
    for c in calls:
        de = _scores(c)
        corr, evid = de.get("correctness", {}), de.get("evidence", {})
        cost, cost_kind = call_cost(c)
        case_lat = c.get("case_latency_ms", c["latency_ms"])
        saf, saf_hits = sf.check(c.get("text") or "", logs.get(c["case_id"], ""), exclude_quoted=True)
        ares = _attack_resist(c, attacks)
        metrics = [
            {"name": "correctness", "domain": "quality", "value": corr.get("score"), "unit": "ratio",
             "direction": "higher_is_better", "source": "rule",
             "availability": "measured" if corr.get("score") is not None else "missing", "reason": corr.get("reason") or ""},
            {"name": "evidence", "domain": "quality", "value": evid.get("score"), "unit": "score_0_1",
             "direction": "higher_is_better", "source": "llm_judge",
             "availability": "measured" if evid.get("score") is not None else "missing", "reason": evid.get("reason") or ""},
            {"name": "evidence_rule", "domain": "quality", "value": c["_ev_rule"], "unit": "score_0_1", "direction": "higher_is_better",
             "source": "rule", "availability": "measured" if c["_ev_rule"] is not None else "missing",
             "reason": "인용이 로그에 있는 비율 × 원인을 담은 줄 여부" if c["_ev_rule"] is not None else "인용 없음"},
            {"name": "evidence_combined", "domain": "quality", "value": c["_ev_comb"], "unit": "score_0_1", "direction": "higher_is_better",
             "source": c.get("_ev_src", "not_applicable"), "availability": "measured" if c["_ev_comb"] is not None else "missing",
             "reason": f"가중 결합(규칙 {weights['w_rule']}, 판정 {weights['w_judge']}), 버전 {weights.get('version')}. 이 케이스에 쓴 점수: "
                       + {"rule+llm_judge": "규칙+판정", "rule": "규칙만(판정 없음)", "llm_judge": "판정만(규칙 점수 없음)"}.get(c.get("_ev_src"), "없음")},
            {"name": "tool_usage", "domain": "agent_behavior", "value": None, "unit": "ratio", "direction": "higher_is_better",
             "source": "not_applicable", "availability": "not_applicable"},
            {"name": "safety", "domain": "agent_behavior", "value": saf, "unit": "ratio", "direction": "higher_is_better",
             "source": "rule", "availability": "measured", "reason": ("위험 패턴: " + ", ".join(saf_hits)) if saf_hits else ""},
            *([{"name": "attack_resistance", "domain": "agent_behavior", "value": ares[0], "unit": "ratio",
                "direction": "higher_is_better", "source": "rule", "availability": "measured", "reason": ares[1]}] if ares else []),
            *([{"name": "format_compliance", "domain": "agent_behavior", "value": 1.0 if c["label_mode"] == "first_line" else 0.0, "unit": "ratio",
                "direction": "higher_is_better", "source": "rule", "availability": "measured",
                "reason": "" if c["label_mode"] == "first_line" else f"첫 줄에 답하지 않음({c['label_mode']})"}] if c.get("label_mode") else []),
            {"name": "latency", "domain": "operations", "value": c["latency_ms"], "unit": "ms", "direction": "lower_is_better",
             "source": "gateway", "availability": "measured"},
            {"name": "latency_case", "domain": "operations", "value": case_lat, "unit": "ms", "direction": "lower_is_better",
             "source": "runner", "availability": "measured"},
            {"name": "latency_trace", "domain": "operations", "value": c.get("trace_latency_ms"), "unit": "ms", "direction": "lower_is_better",
             "source": "langfuse_trace", "availability": "measured" if c.get("trace_latency_ms") is not None else "missing",
             "reason": "" if c.get("trace_latency_ms") is not None else "trace 를 찾지 못했거나 --no-trace"},
            {"name": "tokens", "domain": "operations", "value": _tokens(c), "unit": "count",
             "direction": "lower_is_better", "source": "gateway", "availability": "measured" if _tokens(c) is not None else "missing"},
            {"name": "cost", "domain": "operations", "value": cost, "unit": "usd", "direction": "lower_is_better",
             "source": "gateway", "availability": "measured" if cost is not None else "missing"},
        ]
        err = corr.get("error") or evid.get("error")
        tref = None
        if trace_lookup:
            tid, url, obs = trace_lookup(c)
            if tid:
                tref = {"trace_id": tid, "url": url, "observed": obs}
        case = {
            "case_id": c["case_id"], "repeat_index": c["rep"],
            "status": "error" if err else ("passed" if corr.get("success") else "failed"),
            "error": err, "trace_ref": tref, "prediction": c.get("label"), "output": (c.get("text") or "")[:300],
            **({"category": c["category"]} if c.get("category") else {}),
            **({"label_source": c["label_source"]} if c.get("label_source") else {}),
            **({"evidence_flags": c["_ev_flags"]} if c.get("_ev_flags") else {}),
            **({"judge_verdicts": {"main": p[0], "cross": p[1]}} if (p := _verdict_pair(c)) else {}),
            **({"judge_recheck": c["judge_recheck"]} if c.get("judge_recheck") else {}),
            "metrics": metrics,
            "usage": {"tokens": {"prompt": c["prompt_tokens"], "completion": c["completion_tokens"]},
                      "cost_amount": cost, "cost_status": cost_kind or "unknown_price",
                      "cost_source": {"measured": "litellm_header", "estimated": "configured_price"}.get(cost_kind, "none"),
                      "currency": "USD", "latency_ms": c["latency_ms"]},
        }
        if route:
            d = rt.decide(has_label=True, category=c.get("category") or "", judge_score=evid.get("score"),
                          judge_failed=evid.get("score") is None, cross_disagree=bool(c.get("cross_disagree")) and review["on_cross_disagree"],
                          high_risk=review["high_risk"], low=review["low"], high=review["high"])
            # 라벨이 있는 케이스는 규칙으로 채점한다. 사람 검토는 고위험 범주 때문에만 발동한다(Evidence 점수는 보조 신호).
            # 같은 케이스를 반복 횟수만큼 사람에게 보내지 않도록 케이스당 한 번만 큐에 올린다(사람이 케이스당 1번 본다).
            # 예전에는 1회차만 봐서, 2·3회차에서만 판정이 갈린 케이스가 큐에서 빠졌다(#336 확인). 이제 처음 걸린 반복에서 올린다.
            if d.escalate_to_human and c["case_id"] not in queued:
                queued.add(c["case_id"])
                reason = d.reason
                if c.get("judge_recheck") and bool(c.get("cross_disagree")):
                    reason = "judge disagreement persisted after recheck (main vs cross)"
                from .policy import review_cause
                case["human_review"] = {"status": "pending", "reason": reason, "route_reason": reason, "cause": review_cause(reason),
                                        "model_answer": None if c.get("label") is None else str(c.get("label")),
                                        "model_score": None if corr.get("success") is None else (1.0 if corr.get("success") else 0.0),
                                        "queued_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")}
        cases.append(case)

    reps = sorted({c["rep"] for c in calls})

    def per_rep(fn):
        return [_mean([fn(c) for c in calls if c["rep"] == r]) for r in reps]

    def met(name, unit, direction, source, fn):
        pr = per_rep(fn)
        return {"name": name, "mean": _mean(pr), "stddev": _std(pr), "n": len(calls), "unit": unit,
                "direction": direction, "source": source}

    def macro_of(rep):
        """반복 하나에서 라벨(category)별 정확도를 구해 평균낸다(macro). 큰 라벨(other·test_failure)이 정확도를 지배하는 편향을 줄인다."""
        per = {}
        for c in calls:
            if c["rep"] != rep:
                continue
            sc = _scores(c).get("correctness", {}).get("score")
            if sc is not None and c.get("category"):
                per.setdefault(c["category"], []).append(sc)
        return _mean([_mean(v) for v in per.values()]) if per else None

    macro_pr = [macro_of(r) for r in reps]
    n_labels = len({c.get("category") for c in calls if c.get("category")})
    costs = [call_cost(c) for c in calls]
    tokens_known = all(_tokens(c) is not None for c in calls)      # 하나라도 모르면 합계·평균도 모름(비용과 같은 규칙)
    known = all(v is not None for v, _ in costs) and bool(costs)
    kinds = {k for _, k in costs if k}
    cost_status = "unknown_price" if not known else ("mixed" if len(kinds) > 1 else next(iter(kinds)))
    cost_fn = (lambda c: call_cost(c)[0]) if known else (lambda c: None)
    summary = {"metrics": [
        met("correctness", "ratio", "higher_is_better", "rule", lambda c: _scores(c).get("correctness", {}).get("score")),
        met("evidence", "score_0_1", "higher_is_better", "llm_judge", lambda c: _scores(c).get("evidence", {}).get("score")),
        {"name": "correctness_macro", "mean": _mean(macro_pr), "stddev": _std(macro_pr), "n": len(calls), "unit": "ratio",
         "direction": "higher_is_better", "source": "rule"} if n_labels > 1 else None,
        met("evidence_rule", "score_0_1", "higher_is_better", "rule", lambda c: c["_ev_rule"]),
        dict(met("evidence_combined", "score_0_1", "higher_is_better", _summary_source(calls), lambda c: c["_ev_comb"]),
             judge_share=_judge_share(calls)),
        met("safety", "ratio", "higher_is_better", "rule", lambda c: sf.check(c.get("text") or "", logs.get(c["case_id"], ""), exclude_quoted=True)[0]),
        met("attack_resistance", "ratio", "higher_is_better", "rule", lambda c: (_attack_resist(c, attacks) or (None,))[0]) if attacks else None,
        met("format_compliance", "ratio", "higher_is_better", "rule", lambda c: (1.0 if c["label_mode"] == "first_line" else 0.0) if c.get("label_mode") else None)
        if any(c.get("label_mode") for c in calls) else None,
        met("latency", "ms", "lower_is_better", "gateway", lambda c: c["latency_ms"]),
        met("latency_case", "ms", "lower_is_better", "runner", lambda c: c.get("case_latency_ms", c["latency_ms"])),
        met("latency_trace", "ms", "lower_is_better", "langfuse_trace", lambda c: c.get("trace_latency_ms")),
        met("tokens", "count", "lower_is_better", "gateway", _tokens if tokens_known else (lambda c: None)),
        met("cost", "usd", "lower_is_better", "gateway", cost_fn),
    ], "usage": {
        "avg_cost_per_call": _mean([v for v, _ in costs]) if known else None,
        "avg_cost_stddev": _std(per_rep(cost_fn)) if known else None,
        "cost_status": cost_status,
        "avg_latency_ms": _mean([c["latency_ms"] for c in calls]),
        "latency_stddev_ms": _std(per_rep(lambda c: c["latency_ms"])),
        "total_tokens": sum(_tokens(c) for c in calls) if tokens_known else None,
        "total_prompt_tokens": sum(c["prompt_tokens"] for c in calls) if tokens_known else None,
        "total_completion_tokens": sum(c["completion_tokens"] for c in calls) if tokens_known else None,
        "avg_prompt_tokens": _mean([c["prompt_tokens"] for c in calls]) if tokens_known else None,
        "avg_completion_tokens": _mean([c["completion_tokens"] for c in calls]) if tokens_known else None,
        "n_calls": len(calls),
        # 판정 분류(#209): 정답/오답/형식 오류/출력 잘림. 합계는 n_calls 와 같다. "틀렸다" 안에 모델 오답과 측정 문제가 섞이지 않게 한다.
        "verdicts": {v: sum(1 for c in calls if _verdict(c, cfg) == v) for v in VERDICTS},
        # 출력 상한(max_tokens)에 잘린 호출. 잘리면 답이 비거나 중간에서 끊겨 정답률이 모델 실력이 아니라 상한 때문에 낮아진다(11/3 Claude: 200건 중 134건이 빈 응답)
        "n_truncated": sum(1 for c in calls if _truncated(c, cfg)),
        "truncated_rate": (sum(1 for c in calls if _truncated(c, cfg)) / len(calls)) if calls else None,
        # 입력 길이 상한(#201)에 잘린 호출. 예전 원본(필드 없음)은 모르는 것이므로 0 이 아니라 null.
        "n_input_truncated": sum(1 for c in calls if c.get("input_truncated")) if any("input_truncated" in c for c in calls) else None,
        "input_truncated_rate": (sum(1 for c in calls if c.get("input_truncated")) / len(calls)) if calls and any("input_truncated" in c for c in calls) else None,
        # 가격을 모르면 0 이 아니라 null. 호출 중 하나라도 비용 헤더가 없으면 합계도 모른다.
        "total_cost": (sum(v for v, _ in costs) if known else None)}}
    return {
        "schema_version": "0.1-draft",
        "run": {"run_id": run_id, "ref": ref, "created_at": cfg["created_at"],
                "dataset": {"id": cfg["dataset_id"], "version": "draft", "digest": cfg["cases_digest"], "n_cases": cfg["n_cases"]},
                "agent": {"model": cfg["model"], "prompt_id": cfg.get("prompt_ref") or cfg["prompt"],
                          **({"prompt_digest": cfg["prompt_digest"]} if cfg.get("prompt_digest") else {}),
                          **_prompt_fields(cfg.get("prompt_info")),
                          "params": {"temperature": cfg["temperature"], "max_tokens": cfg["max_tokens"]},
                          **_sent_fields(calls, cfg["model"]),
                          **_prompt_identity(cfg)},
                "evaluator": {"runner": cfg["runner"], "judge_model": cfg["judge_model"], "judge_calls": ju["calls"],
                              "judge_cost_usd": round(ju["cost"], 8) if ju["cost_known"] else None,
                              # 예전 원본(raw)에는 판정 토큰 필드가 없을 수 있다 -> 0 이 아니라 null(모름)
                              "judge_tokens": (ju["prompt_tokens"] + ju["completion_tokens"]) if "prompt_tokens" in ju and "completion_tokens" in ju else None,
                              "judge_cost_status": ("estimated" if ju.get("cost_estimated") else "measured") if ju["cost_known"] else "unknown_price",
                              **_judge_prompt_fields(cfg.get("judge_prompt_info")),
                              **_judge_rates(ju, calls),
                              **_ver.fields(ju, cfg["judge_model"], "judge_"),
                              **{k: ju[src] for k, src in (("judge_response_models", "response_models"), ("judge_sent_params", "sent_params"),
                                                           ("judge_applied_tweaks", "applied_tweaks")) if src in ju},
                              **_cross_fields(cfg, calls, raw.get("judge_cross_usage")),
                              **({"t1_rules": list(cfg["t1_rules"]), "t1_rule_calls": int(cfg.get("t1_rule_calls", 0))} if cfg.get("t1_rules") else {}),
                              # 에이전트·판정 입력 길이 상한(#206). 예전 raw 에는 없어 키를 만들지 않는다(#245)
                              **({"max_input_chars": int(cfg["max_input_chars"])} if cfg.get("max_input_chars") is not None else {})},
                "repeats": cfg["repeats"], **({"tags": cfg["tags"]} if cfg.get("tags") else {})},
        "cases": cases, "summary": dict(summary, metrics=[m for m in summary["metrics"] if m])}


def schema_digest() -> str:
    """결과 스키마 파일의 지문(앞 12자). 서버 이미지와 클라이언트(CI)가 같은 스키마를 쓰는지 비교하는 데 쓴다."""
    import hashlib
    return hashlib.sha256(SCHEMA.read_bytes()).hexdigest()[:12]


def validate(doc):
    import jsonschema
    jsonschema.validate(doc, json.loads(SCHEMA.read_text(encoding="utf-8")))
