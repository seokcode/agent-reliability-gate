"""평가 실행기: 에이전트(분류 프롬프트)를 LiteLLM 으로 실행하고 DeepEval 로 채점해 원본 결과(raw dict)를 돌려준다.
지표: correctness(규칙: 라벨 정확 일치, source=rule), evidence(GEval: 로그 근거 인용, source=llm_judge).
각 호출에는 결정적 trace id 를 붙여 LiteLLM -> Langfuse 로 보낸다(케이스 -> trace 연결)."""
import asyncio, concurrent.futures as cf, json, os, pathlib, threading, time

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")
from . import common as ac  # noqa: E402
from . import versions as _ver  # noqa: E402

# 판정 기준의 출처는 공개 템플릿 arg/prompts/templates/judge_evidence.txt 다(docs/prompts.md). 기본 렌더는 예전 하드코딩 문자열과 바이트 단위로 같다(tests/test_prompts.py).
from . import prompts as _pm  # noqa: E402
EVIDENCE_CRITERIA = _pm.load("judge-evidence").text()


class JudgeRunError(RuntimeError):
    """판정을 하나도 쓸 수 없었다(모든 판정 호출이 실패). 오류를 무시하고 0점처럼 보고하지 않고 실행을 실패시킨다(#192)."""


class JudgeOutputError(ValueError):
    """판정 응답을 점수로 쓸 수 없다(잘림·형식 위반). DeepEval 이 이 예외를 지표 error 로 남겨 케이스가 status=error 가 된다(#192)."""


def judge_output(r: dict, schema, usage: dict, lock: threading.Lock):
    """판정 호출 한 번의 응답 처리: 사용량·finish_reason 집계 후 schema 로 파싱한다.
    출력 상한에 잘린 응답(finish_reason=length)은 앞부분이 우연히 JSON 이어도 **파싱하지 않는다** — 잘린 판정이 점수로 섞이지 않게."""
    truncated = r.get("finish_reason") == "length"
    with lock:
        usage["truncated"] = usage.get("truncated", 0) + (1 if truncated else 0)
    text = r["text"]
    if schema is None:
        return text
    if truncated:
        raise JudgeOutputError("판정 응답이 출력 상한에 잘렸다(finish_reason=length) — 점수로 쓰지 않는다")
    import re
    m = re.search(r"\{.*\}", text, re.S)
    try:
        return schema.model_validate_json(m.group(0) if m else text)
    except Exception as e:
        with lock:
            usage["parse_fail"] = usage.get("parse_fail", 0) + 1
        raise JudgeOutputError(f"판정 응답 형식이 맞지 않는다(JSON 파싱 실패): {type(e).__name__}") from None


def score_evidence(items: list[tuple[str, str, str]], judge: str, criteria: str, threshold: float = 0.5) -> tuple[dict, dict]:
    """(이름, 입력, 에이전트 출력) 목록을 `judge` 로 근거(evidence) 채점만 한다(#187 rejudge). 에이전트는 부르지 않는다.
    arg run 의 판정과 같은 GEval 설정(INPUT·ACTUAL_OUTPUT, 출력 상한 900, 잘린 판정은 점수로 쓰지 않음)을 쓴다.
    반환: ({이름: {score, success, error}}, 사용량)."""
    from deepeval import evaluate
    from deepeval.evaluate.configs import AsyncConfig, CacheConfig, DisplayConfig, ErrorConfig
    from deepeval.metrics import GEval
    from deepeval.models import DeepEvalBaseLLM
    from deepeval.test_case import LLMTestCase, LLMTestCaseParams

    usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0}
    lock = threading.Lock()

    class Judge(DeepEvalBaseLLM):
        def __init__(self):
            self.model = judge

        def load_model(self):
            return None

        def generate(self, prompt, schema=None):
            r = ac.call_llm(judge, prompt, 0.0, 900, metadata={"trace_name": "arg-rejudge", "tags": ["arg", "rejudge"]})
            with lock:
                usage["calls"] += 1
                usage["prompt_tokens"] += r["prompt_tokens"]
                usage["completion_tokens"] += r["completion_tokens"]
            return judge_output(r, schema, usage, lock)

        async def a_generate(self, prompt, schema=None):
            return await asyncio.to_thread(self.generate, prompt, schema)

        def get_model_name(self):
            return judge

    metric = GEval(name="evidence", criteria=criteria, evaluation_params=[LLMTestCaseParams.INPUT, LLMTestCaseParams.ACTUAL_OUTPUT],
                   model=Judge(), threshold=threshold, async_mode=True)
    tcs = [LLMTestCase(name=name, input=inp, actual_output=out) for name, inp, out in items]
    res = evaluate(test_cases=tcs, metrics=[metric], async_config=AsyncConfig(run_async=True, max_concurrent=6),
                   display_config=DisplayConfig(show_indicator=False, print_results=False),
                   cache_config=CacheConfig(write_cache=False, use_cache=False), error_config=ErrorConfig(ignore_errors=True))
    scores = {}
    for tr in res.test_results:
        m = tr.metrics_data[0] if tr.metrics_data else None
        scores[tr.name] = {"score": m.score if m else None, "success": bool(m.success) if m and m.score is not None else None,
                           "error": (m.error if m else "no result")}
    return scores, usage


class CasesError(ValueError):
    """케이스 파일 형식 오류. 모델을 부르기 전에 알린다."""


def load_cases(path, limit=0):
    try:
        text = pathlib.Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise CasesError(f"{path}: {e}") from None
    rows = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError as e:
            raise CasesError(f"{path}: {n}번째 줄이 JSON 이 아니다({e})") from None
        if not isinstance(row, dict):
            raise CasesError(f"{path}: {n}번째 줄은 JSON 객체여야 한다")
        missing = [k for k in ("id", "category", "evidence", "expected_root_cause") if k not in row]
        if missing:
            raise CasesError(f"{path}: {n}번째 줄에 필드가 없다: {', '.join(missing)}")
        if not isinstance(row["evidence"], str) or not isinstance(row.get("accept") or [], list):
            raise CasesError(f"{path}: {n}번째 줄의 evidence 는 문자열, accept 는 목록이어야 한다")
        rows.append(row)
    return rows[:limit] if limit else rows


def load_labels(cases_path):
    """케이스 파일과 같은 폴더의 labels.json (없으면 ARG_DATA_DIR)."""
    p = pathlib.Path(cases_path).with_name("labels.json")
    if not p.exists():
        p = ac.data_dir() / "labels.json"
    return json.loads(p.read_text(encoding="utf-8"))


prompt_digest = _ver.prompt_digest      # 같은 함수(arg/versions.py). 예전 import 경로 호환


def load_prompt(name, prompts_dir=None):
    d = pathlib.Path(prompts_dir) if prompts_dir else ac.data_dir() / "prompts"
    return (d / f"{name}.txt").read_text(encoding="utf-8")


def make_exact_label_metric(labels):
    """규칙 지표 correctness 를 만든다(모듈 수준으로 꺼내 모델 호출 없이 시험할 수 있게 한다, #209)."""
    from deepeval.metrics import BaseMetric

    class ExactLabelMetric(BaseMetric):
        """규칙 지표(결정적, LLM 없음): 에이전트가 낸 라벨이 정답과 정확히 같은가."""
        def __init__(self, threshold: float = 1.0):
            self.threshold, self.evaluation_model = threshold, None
            self.error = self.score = self.success = self.reason = None

        def measure(self, test_case, *args, **kwargs) -> float:
            pred, _ = ac.parse_label(test_case.actual_output, labels)
            exp = (test_case.expected_output or "").strip()
            extra = set((getattr(test_case, "metadata", None) or {}).get("accept") or [])      # 정답이 여럿인 케이스(#209)
            self.score = 1.0 if (pred == exp or pred in extra) else 0.0
            self.success = self.score >= self.threshold
            self.reason = f"pred={pred!r} expected={exp!r}" + (f" accept={sorted(extra)}" if extra else "")
            return self.score

        async def a_measure(self, test_case, *args, **kwargs) -> float:
            return self.measure(test_case)

        def is_successful(self) -> bool:
            return bool(self.success)

        @property
        def __name__(self):
            return "correctness"
    return ExactLabelMetric


def run(model, prompt, cases_path, repeats=3, workers=4, judge="solar-pro4", max_tokens=120, temperature=0.0,
        limit=0, run_id="local", ref="local", prompts_dir=None, log=print, tags=None, guard=None,
        cross_judge=None, cross_labels=None, t1_rules=None, cross_recheck=False,
        max_input_chars=ac.DEFAULT_MAX_INPUT_CHARS, prompt_res=None, judge_set=None, prompt_text=None,
        prompt_ref=None, prompt_source=None, agent_fn=None, review=None):
    from deepeval import evaluate
    from deepeval.evaluate.configs import AsyncConfig, CacheConfig, DisplayConfig, ErrorConfig
    from deepeval.metrics import BaseMetric, GEval
    from deepeval.models import DeepEvalBaseLLM
    from deepeval.test_case import LLMTestCase, LLMTestCaseParams

    labels = load_labels(cases_path)
    from . import t1_rules as t1
    t1_on = t1.parse(t1_rules)   # 결정적 1차 규칙(모델 호출 생략). 기본 꺼짐: 정답이 있는 평가에서 모델 점수가 오염되지 않게

    ExactLabelMetric = make_exact_label_metric(labels)

    class JudgeLLM(DeepEvalBaseLLM):
        """DeepEval 판정 모델 = LiteLLM 경유 모델. DeepEval 은 판정 비용을 알려 주지 않으므로(evaluation_cost=None)
        호출마다 토큰·비용을 여기서 직접 합산한다."""
        def __init__(self, model="solar-pro4"):
            self.model, self._lock = model, threading.Lock()
            self.usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost": 0.0, "cost_known": True,
                          "truncated": 0, "parse_fail": 0}

        def load_model(self):
            return None

        def generate(self, prompt: str, schema=None):
            r = ac.call_llm(self.model, prompt, 0.0, 900,
                            metadata={"trace_name": f"arg-judge-{ref}", "tags": ["arg", "judge", run_id], "session_id": run_id})
            with self._lock:
                u = self.usage
                u["calls"] += 1; u["prompt_tokens"] += r["prompt_tokens"]; u["completion_tokens"] += r["completion_tokens"]
                if r["cost_header"] is not None and ac.price_registered(self.model):
                    u["cost"] += r["cost_header"]
                elif r.get("cost_estimate") is not None:      # 헤더 없음: 설정 단가로 추정(#45). 측정과 구분해 표시한다
                    u["cost"] += r["cost_estimate"]
                    u["cost_estimated"] = True
                else:
                    u["cost_known"] = False
                # 판정 모델 식별자·실제 전송 매개변수(#191). 별칭 뒤 스냅샷이 바뀌면 비교 불가로 잡는다
                if r.get("response_model") and r["response_model"] not in u.setdefault("response_models", []):
                    u["response_models"].append(r["response_model"])
                if "sent_params" in r and r["sent_params"] not in u.setdefault("sent_params", []):
                    u["sent_params"].append(r["sent_params"])
                u["applied_tweaks"] = sorted(set(u.get("applied_tweaks", [])) | set(r.get("applied_tweaks") or []))
                _ver.observe_usage(u, r)          # 응답 식별자별 호출 수·게이트웨이 모델 이름·식별자·버전(arg/versions.py)
            return judge_output(r, schema, self.usage, self._lock)

        async def a_generate(self, prompt: str, schema=None):
            return await asyncio.to_thread(self.generate, prompt, schema)

        def get_model_name(self):
            return self.model

    cases = load_cases(cases_path, limit)
    bad = [(c["id"], x) for c in cases for x in (c.get("accept") or []) if x not in labels]
    if bad:
        raise ValueError(f"accept 의 라벨이 labels.json 에 없다(오타이거나 라벨 집합을 먼저 고칠 것): {bad[:5]}")
    # 분류 프롬프트: 호출부(arg run)가 해석해 넘겼으면 그것(내장 템플릿 + 사용자 덮어쓰기), 아니면 예전처럼 파일.
    tmpl = prompt_text if prompt_text is not None else load_prompt(prompt, prompts_dir)
    from . import prompts as _prompts
    # 판정 프롬프트(criteria + 재검토 질문): 덮어쓰기가 없으면 권장본(= EVIDENCE_CRITERIA 와 바이트 단위로 같다)
    jset = judge_set or _prompts.resolve_judge()
    criteria = jset.evidence.text
    priced = ac.price_registered(model)
    configured = model in ac.configured_prices()     # 게이트웨이가 비용을 주지 않으면 설정 단가로 추정한다(#45)
    if guard is not None and guard.max_cost is not None and not (priced or configured):
        from .budget import BudgetExceeded
        raise BudgetExceeded(f"모델 {model!r} 의 가격이 등록돼 있지 않아 비용 상한을 쓸 수 없다(비용을 0원으로 보지 않는다)")

    def run_agent(job):
        case, rep = job
        # LiteLLM 의 Langfuse(OTEL) 콜백은 metadata.trace_id 를 무시하고 임의 trace id 를 만든다(2026-10-19 실행확인).
        # 대신 호출마다 고유한 generation_name 을 주고, 실행 뒤 Langfuse 에서 이름으로 실제 trace id 를 찾는다.
        if t1_on:
            hit = t1.apply(case["evidence"], t1_on)
            if hit is not None:     # 모델 호출 없음: 토큰·비용·지연 0, label_source=rule
                rc = t1.rule_call(case["id"], rep, hit)
                rc["category"] = None
                return rc
        gen = f"agent-{case['id']}-r{rep}"
        t0 = time.time()
        if guard is not None:
            guard.check()
        evidence, cut, n_chars = ac.cap_input(case["evidence"], max_input_chars)
        if agent_fn is not None:      # `arg run --entry`: 사용자 함수가 답한다(arg/sdk/entry.py). 모델 호출은 그 함수 안에서 일어난다
            r = agent_fn({**case, "evidence": evidence}, rep)
        else:
            r = ac.call_llm(model, _prompts.fill_log(tmpl, evidence), temperature, max_tokens,
                            metadata={"trace_name": f"arg-{ref}", "generation_name": gen,
                                      "tags": ["arg", ref, run_id], "session_id": run_id})
        if guard is not None:
            guard.add(r["prompt_tokens"], r["completion_tokens"], r["cost_header"] if r["cost_header"] is not None else r.get("cost_estimate"))
        label, evid, label_mode = ac.parse_label_ex(r["text"], labels)
        r.update({"input_truncated": cut, "input_chars": n_chars, "case_id": case["id"], "rep": rep, "label": label, "label_mode": label_mode, "evidence_text": evid, "gen_name": gen,
                  "case_latency_ms": (time.time() - t0) * 1000.0})
        return r

    jobs = [(c, rep) for rep in range(1, repeats + 1) for c in cases]
    t0 = time.time()
    with cf.ThreadPoolExecutor(workers) as ex:
        calls = list(ex.map(run_agent, jobs))
    log(f"agent calls done: {len(calls)} in {time.time()-t0:.0f}s")
    _vu = _ver.from_calls([c for c in calls if "sent_params" in c])
    if _ver.mixed(list(_vu.get("response_model_counts") or {})) or _ver.mixed(_vu.get("gateway_model_names")):
        log(f"경고: 에이전트 모델 `{model}` 에서 한 실행 안에 서로 다른 식별자가 관측됐다 "
            f"(응답 {dict(_vu.get('response_model_counts') or {})}, 게이트웨이 {_vu.get('gateway_model_names')}) — 실행 도중 모델이 바뀌었을 수 있다")

    judge_llm = JudgeLLM(judge)
    evidence_metric = GEval(name="evidence", criteria=criteria,
                            evaluation_params=[LLMTestCaseParams.INPUT, LLMTestCaseParams.ACTUAL_OUTPUT],
                            model=judge_llm, threshold=0.5, async_mode=True)
    by_id = {c["id"]: c for c in cases}
    tcs = [LLMTestCase(name=f"{c['case_id']}#r{c['rep']}", input=ac.cap_input(by_id[c["case_id"]]["evidence"], max_input_chars)[0],
                       actual_output=c["text"], expected_output=by_id[c["case_id"]]["expected_root_cause"],
                       metadata={"accept": list(by_id[c["case_id"]].get("accept") or [])}) for c in calls]
    use_judge = judge not in (None, "", "none")  # --judge none: Evidence(판정) 없이 규칙 지표만(빠르고 판정 비용 0)
    # 규칙이 라벨을 확정한 호출은 모델 출력이 아니므로 근거 판정(LLM)을 하지 않는다(비용 0, Evidence 는 '없음'으로 남는다).
    judge_idx = [i for i, c in enumerate(calls) if c.get("label_source") != "rule"]
    results = []
    if judge_idx:
        res = evaluate(test_cases=[tcs[i] for i in judge_idx], metrics=[ExactLabelMetric()] + ([evidence_metric] if use_judge else []),
                       async_config=AsyncConfig(run_async=True, max_concurrent=6),
                       display_config=DisplayConfig(show_indicator=False, print_results=False),
                       cache_config=CacheConfig(write_cache=False, use_cache=False),
                       # 판정 하나가 잘리거나 형식이 틀려도 실행 전체(이미 비용을 낸 에이전트 호출)를 버리지 않는다: 케이스 error 로 남긴다(#192)
                       error_config=ErrorConfig(ignore_errors=True))
        results = res.test_results
    scores = {}
    for tr in results:
        scores[tr.name] = {(m.name or "").split(" ")[0]: {"score": m.score, "success": m.success, "reason": m.reason, "error": m.error}
                           for m in tr.metrics_data}
    for i, c in enumerate(calls):    # 규칙 호출의 정답 여부는 같은 규칙 지표(정확히 같은 라벨인가)로 직접 채점한다(LLM 없음)
        if c.get("label_source") == "rule":
            exp = (tcs[i].expected_output or "").strip()
            acc = set(by_id[c["case_id"]].get("accept") or [])
            ok = 1.0 if (c["label"] == exp or c["label"] in acc) else 0.0
            scores[tcs[i].name] = {"correctness": {"score": ok, "success": ok >= 1.0, "reason": f"pred={c['label']!r} expected={exp!r} (T1 규칙)", "error": None}}
    for c in calls:
        c["judge_scores"] = scores.get(f"{c['case_id']}#r{c['rep']}", {})
        c["category"] = by_id[c["case_id"]].get("category")
    judged = [c["judge_scores"]["evidence"] for c in calls if "evidence" in c["judge_scores"]]
    if use_judge and judged and all(e.get("error") for e in judged):
        # ignore_errors 는 401·키 오류도 삼킨다: 판정이 전부 실패했으면 점수 없는 결과를 내지 않고 멈춘다
        raise JudgeRunError(f"모든 판정 호출이 실패했다({len(judged)}건). 첫 오류: {str(judged[0].get('error'))[:300]}")

    # 교차 판정(arg/judges.py): 고위험 라벨 케이스만 다른 모델로 같은 기준(EVIDENCE_CRITERIA)을 한 번 더 채점한다.
    # 교차 모델의 키가 없거나 호출이 실패해도 전체 실행은 실패시키지 않고 건너뛴 사실만 기록한다(오픈소스라 제공사가 사용자마다 다르다).
    from . import judges
    cross_on = use_judge and not judges.is_off(cross_judge)
    cross_labels_t = judges.parse_labels(cross_labels)
    cross_status, cross_usage = None, None
    if cross_on:
        idxs = judges.cross_targets(calls, cross_labels_t)
        if not idxs:
            cross_status = "skipped_no_targets"
        else:
            cross_llm = JudgeLLM(cross_judge)
            cross_metric = GEval(name="evidence", criteria=criteria,
                                 evaluation_params=[LLMTestCaseParams.INPUT, LLMTestCaseParams.ACTUAL_OUTPUT],
                                 model=cross_llm, threshold=0.5, async_mode=True)
            try:
                cres = evaluate(test_cases=[tcs[i] for i in idxs], metrics=[cross_metric],
                                async_config=AsyncConfig(run_async=True, max_concurrent=6),
                                display_config=DisplayConfig(show_indicator=False, print_results=False),
                                cache_config=CacheConfig(write_cache=False, use_cache=False),
                                error_config=ErrorConfig(ignore_errors=True))
                cscores = {tr.name: {"score": m.score, "success": m.success, "reason": m.reason, "error": m.error}
                           for tr in cres.test_results for m in tr.metrics_data}
                got = 0
                for i in idxs:
                    c = calls[i]
                    cs = cscores.get(tcs[i].name) or {}
                    c["judge_cross_scores"] = {"evidence": cs}
                    ms = (c["judge_scores"].get("evidence") or {})
                    if cs.get("score") is not None and ms.get("score") is not None:
                        got += 1
                        c["cross_disagree"] = bool(ms.get("success")) != bool(cs.get("success"))
                cross_status = "ok" if got else "unavailable"
                if cross_recheck:
                    # 갈린 호출만 1회 재검토(조정 라운드). 일치하면 사람 검토를 생략하고, 그래도 갈리면 사람 검토로 보낸다.
                    dis = [i for i in idxs if calls[i].get("cross_disagree")]

                    def _recheck(i):
                        c = calls[i]
                        ms = c["judge_scores"].get("evidence") or {}
                        cs = c["judge_cross_scores"]["evidence"]
                        return i, judges.recheck_call(judge_llm.generate, cross_llm.generate, criteria,
                                                      ac.cap_input(by_id[c["case_id"]]["evidence"], max_input_chars)[0], c["text"],
                                                      bool(ms.get("success")), ms.get("reason"), bool(cs.get("success")), cs.get("reason"),
                                                      jset.recheck)
                    if dis:
                        with cf.ThreadPoolExecutor(min(workers, 4)) as ex2:
                            for i, rr in ex2.map(_recheck, dis):
                                calls[i]["judge_recheck"] = rr
                                calls[i]["cross_disagree"] = not rr["resolved"]   # 재검토 후에도 갈릴 때만 사람 검토
                        rs = judges.recheck_summary(calls)
                        log(f"교차 판정 갈림 {rs['triggered']}건 재검토: 일치 {rs['resolved']}건(사람 검토 생략), 여전히 갈림 {rs['persisted']}건(사람 검토)")
            except Exception as e:  # 잔액 부족·키 없음·미등록 모델 등: 교차만 건너뛴다
                cross_status = "unavailable"
                log(f"교차 판정 {cross_judge!r} 건너뜀(전체 실행은 계속): {type(e).__name__}: {str(e)[:160]}")
            cross_usage = cross_llm.usage
            if cross_status == "unavailable":
                log(judges.unavailable_notice(cross_judge))      # 키 없음·모델 미등록 등: 실행은 계속하고 안내는 이 한 번뿐
    return {"config": {"cases_file": str(cases_path), "cases_digest": ac.cases_digest(cases_path),
                       "dataset_id": pathlib.Path(cases_path).stem, "n_cases": len(cases), "model": model, "prompt": prompt, "prompt_digest": prompt_digest(tmpl),
                       "prompt_ref": prompt_ref or prompt, "prompt_source": prompt_source or ("builtin" if prompt_res is not None else "file"),
                       **({"prompt_info": _prompts.info(prompt_res)} if prompt_res is not None else {}),
                       "judge_prompt_info": jset.info(),
                       "repeats": repeats, "temperature": temperature, "max_tokens": max_tokens, "judge_model": judge,
                       "agent_price_registered": priced, "agent_price_configured": configured, "max_input_chars": max_input_chars, "runner": "deepeval", "run_id": run_id, "ref": ref,
                       **({"tags": tags} if tags else {}),
                       **({"review": dict(review)} if review else {}),
                       **({"t1_rules": list(t1_on), "t1_rule_calls": sum(1 for c in calls if c.get("label_source") == "rule")} if t1_on else {}),
                       **({"cross_judge_model": cross_judge, "cross_labels": list(cross_labels_t), "cross_status": cross_status,
                                    "cross_same_provider": judges.same_provider(judge, cross_judge),
                                    "cross_recheck": bool(cross_recheck)} if cross_on else {}),
                       "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
            "calls": calls, "judge_usage": judge_llm.usage,
            **({"judge_cross_usage": cross_usage} if cross_usage else {})}
