"""arg 명령줄 도구.
  arg run     --ref base --model solar-mini4 --prompt ci_terse --out out/base.json   실행 + 변환(+ trace 확인·사람 검토 큐)
  arg convert --raw out/x.raw.json --out out/x.json                                  원본 -> 공통 JSON
  arg rescore --raw out/x.raw.json --cases new.jsonl --out out/x2.raw.json            저장된 응답을 새 정답으로 재채점(모델 호출 없음, #209)
  arg split   --cases c.jsonl --out-dir out/split [--hidden-frac 0.3 --seed 0]        공개/비공개 결정적 분리(#209)
  arg compare out/base.json out/head.json [--out-dir out] [--name cmp]              비교(JSON + 마크다운), 항상 종료 코드 0
  arg report  out/cmp.json --format github|summary                                  PR 코멘트·job summary 마크다운
  arg review  list|apply|report --run out/head.json                                 사람 검토 항목(임시 판단·최종 결정용 리포트)
  arg publish out/cmp.json --to frontend/public/data                                화면용 정적 JSON 복사
  arg gate    out/cmp.json --policy policies/default.yaml [--allow-not-ready]     release 결정(pass/warn/fail/not_ready), 종료 코드로 CI 를 차단
  arg policy check|calibrate|approve ...                                            정책 임계값 점검·보정 제안·사람의 승인 기록(arg/policy_tools.py)
  arg push-scores --run out/head.json                                               케이스별 점수를 trace 에 score 로 적재(멱등)
  arg usage PATH... [--group team,agent] [--budgets b.yaml --check]                  토큰·비용 집계·예산 검사(읽기 전용, #130)
  arg gen build|verify|synth|import                                                   생성형 평가 케이스 만들기(#129)
  arg db current                                                                    현재 alembic 리비전 + 테이블 drift(없음/누락/초과)
  arg db upgrade [--to head]                                                        alembic upgrade 를 프로그램적으로 실행
  arg db check                                                                      연결 + 스키마 head 검사(exit 0/1/2, CI·헬스체크용)
설정은 환경변수(.env.example 참고). 비교는 report-only 라서 결과가 나빠도 실패 종료 코드를 내지 않는다."""
import argparse, json, os, pathlib, shutil, sys, time

from . import common as ac
from .mdutil import md_cell


def _w(path, doc):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def _r(path):
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def _stdout():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass


def cmd_datasets_suggest(a):
    """사람 감사용 '자동 제안 + 확인만' 목록을 만든다. 결정적 규칙(T1)만 쓰며 모델 호출이 없다. 제안은 정답이 아니다 — 사람이 확인해야 정답이 된다."""
    import csv
    from . import t1_rules as t1
    ids = None
    if a.ids:
        with open(a.ids, encoding="utf-8-sig", newline="") as f:
            ids = [r["id"] for r in csv.DictReader(f)]
    rows = []
    for line in open(a.cases, encoding="utf-8"):
        if not line.strip():
            continue
        c = json.loads(line)
        cid = c.get("id") or c.get("case_id")
        if ids is not None and cid not in ids:
            continue
        log = c.get("evidence") or c.get("log") or ""
        sg = t1.suggest(log)
        rows.append({"id": cid, "repo": c.get("repo", ""), "suggested_label": sg["suggested_label"], "tier": sg["tier"], "rule": sg["rule"],
                     "reason": sg["reason"], "human_label": ""})
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix.lower() == ".json":
        out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    else:
        with open(out, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["id", "repo", "suggested_label", "tier", "rule", "reason", "human_label"])
            w.writeheader(); w.writerows(rows)
    n = sum(1 for r in rows if r["suggested_label"])
    w = sum(1 for r in rows if r["tier"] == "weak")
    print(f"{len(rows)}건 중 자동 제안 {n}건(strict: 래퍼 줄만 있고 실패한 단계의 출력이 없음), 약한 힌트 {w}건(weak: 단계 출력이 있어 원인일 수 있음). "
          f"제안은 정답이 아니며 사람이 확인해야 한다 -> {out}")
    return 0


def cmd_judges(a):
    from . import judges
    print(judges.render(judges.resolve(a.main, a.cross, a.cross_labels)))
    return 0


def cmd_setup(a):
    from . import setup_cmd
    return setup_cmd.run(a)


# ---------------------------------------------------------------- run / convert
def _review_cfg(path):
    """사람 검토 기준 파일(팀이 정함). 키는 high_risk_labels(목록), ambiguous_low·ambiguous_high(0~1), on_cross_disagree(bool)만 받는다."""
    if not path:
        return None
    import yaml
    d = yaml.safe_load(pathlib.Path(path).read_text(encoding="utf-8")) or {}
    allowed = {"high_risk_labels", "ambiguous_low", "ambiguous_high", "on_cross_disagree"}
    if not isinstance(d, dict) or set(d) - allowed:
        raise SystemExit(f"--review-config 는 {sorted(allowed)} 만 가진 매핑이어야 한다")
    if "high_risk_labels" in d and (not isinstance(d["high_risk_labels"], list) or not all(isinstance(x, str) for x in d["high_risk_labels"])):
        raise SystemExit("high_risk_labels 는 문자열 목록이어야 한다")
    lo, hi = d.get("ambiguous_low", 0.3), d.get("ambiguous_high", 0.7)
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (lo, hi)) or not 0 <= lo <= hi <= 1:
        raise SystemExit("ambiguous_low ≤ ambiguous_high 이고 둘 다 0~1 이어야 한다")
    return d


def cmd_run(a):
    from . import adapter, langfuse as lf, runner
    out = pathlib.Path(a.out) if a.out else ac.out_dir() / f"{a.ref}.json"
    run_id = a.run_id or a.ref
    import re as _re
    tags = {}
    for k in ("team", "agent"):
        v = getattr(a, k, None)
        if v:
            if not _re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", v):
                print(f"--{k} 는 소문자 영숫자·_- 1~64자여야 한다: {v!r}", file=sys.stderr)
                return 2
            tags[k] = v
    from .budget import BudgetGuard, BudgetExceeded
    try:
        guard = BudgetGuard(a.max_cost_usd, a.max_total_tokens)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    cases = a.cases or str(ac.data_dir() / "ci_failure_cases.jsonl")
    from . import prompts as _prompts
    _agent_fn = None
    if a.entry:
        from .sdk import entry as _entry
        try:
            _agent_fn = _entry.make_agent_fn(a.entry)
        except (ValueError, ImportError) as e:
            print(f"arg run: --entry 를 불러오지 못했다: {e}", file=sys.stderr)
            return 2
        a.model = a.model or "entry"
        a.prompt = a.prompt or "entry"
    elif not a.model or not a.prompt:
        print("arg run: --model 과 --prompt 가 필요하다(내 함수를 쓰려면 --entry)", file=sys.stderr)
        return 2
    try:
        _vars = _prompts.parse_vars(a.prompt_var)
        if _agent_fn is not None:
            _agent_text, _agent_res = "", None
        else:
            _agent_text, _agent_res = _prompts.resolve_agent(a.prompt, a.prompts_dir,
                                                             _prompts.read_override(a.prompt_override) if a.prompt_override else None, _vars)
        _jset = _prompts.resolve_judge(_prompts.read_override(a.judge_prompt) if a.judge_prompt else None, _vars)
        if _jset.problems:
            raise _prompts.PromptError("판정 프롬프트에 문제가 있다: " + "; ".join(_jset.problems))
    except (_prompts.PromptError, FileNotFoundError) as e:
        print(f"arg run: {e}", file=sys.stderr)
        return 2
    _notice = _prompts.notice_text(_agent_res.changed if _agent_res else None, _jset.changed)
    if _notice:
        print(_notice, file=sys.stderr)      # 한 번만: 실행 시작에
    from . import versions as _ver
    _pname, _pver = _ver.split_ref(a.prompt_ref or a.prompt)
    if _pver is None and _agent_res is None and _agent_fn is None:
        print(f"[프롬프트 버전] `{_pname}`: 버전 정보 없음(파일 이름으로 실행, 내용 지문만 기록). "
              f"`--prompt {_pname}@vN`(파일 {_pname}@vN.txt) 또는 프롬프트 저장소의 버전을 쓰면 결과에 버전이 기록된다", file=sys.stderr)
    t0 = time.time()
    try:
        from . import judges
        for n in judges.notes(a.judge, a.cross_judge):
            print(f"[판정 모델 안내] {n}", file=sys.stderr)
        for w in judges.warnings(a.judge, a.cross_judge):
            print(f"[판정 모델 경고] {w}", file=sys.stderr)
        _pre = None
        from . import preflight as _pf
        if _pf.enabled() and getattr(a, "preflight", "on") != "off":
            try:
                _pre = _pf.ensure({"agent": None if _agent_fn else a.model, "judge": a.judge, "cross_judge": a.cross_judge})
            except _pf.PreflightError as e:
                print(f"arg run: {e}", file=sys.stderr)
                return 2
            for w in _pre["warnings"]:
                print(f"[모델 사전 검증 경고] {w}", file=sys.stderr)
        raw = runner.run(a.model, a.prompt, cases, a.repeats, a.workers, a.judge, a.max_tokens, a.temperature, a.limit,
                         run_id=run_id, ref=a.ref, prompts_dir=a.prompts_dir, log=lambda m: print(m, flush=True),
                         tags=tags or None, guard=guard if guard.active else None, max_input_chars=a.max_input_chars,
                         cross_judge=a.cross_judge, cross_labels=a.cross_labels, t1_rules=a.t1_rules,
                         cross_recheck=a.cross_recheck, prompt_res=_agent_res, judge_set=_jset,
                         prompt_ref=a.prompt_ref, prompt_source=a.prompt_source,
                         prompt_text=(_agent_text if (_agent_res is not None or _agent_fn is not None) else None), agent_fn=_agent_fn,
                         review=_review_cfg(a.review_config))
    except runner.CasesError as e:
        print(f"arg run: 케이스 파일을 읽지 못했다(에이전트 호출 0회): {e}", file=sys.stderr)
        return 2
    except BudgetExceeded as e:
        print(f"예산 상한으로 실행을 멈췄다(결과 파일은 쓰지 않음): {e}", file=sys.stderr)
        return 1
    except runner.JudgeRunError as e:
        print(f"arg run: 판정을 하나도 쓸 수 없어 실행을 멈췄다(결과 파일은 쓰지 않음). 판정 모델 이름·키·게이트웨이를 확인할 것: {e}", file=sys.stderr)
        return 1
    _w(out.with_suffix(".raw.json"), raw)
    checker = None
    if not a.no_trace:
        wait = a.flush_wait
        print(f"trace 수집 대기 {wait}s …", flush=True)
        time.sleep(wait)
        since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0 - 60))  # 이 실행이 시작되기 1분 전부터 조회
        lat = {}
        names = lf.resolve_run(run_id, since, latency_out=lat)
        for rc in raw["calls"]:
            rc["trace_latency_ms"] = lat.get(rc.get("gen_name"))
        print(f"trace 에서 찾은 에이전트 호출: {len(names)}건", flush=True)
        checker = lambda c: ((names.get(c["gen_name"]),
                              lf.trace_url(names[c["gen_name"]]) if c["gen_name"] in names else None,
                              True) if c["gen_name"] in names else (None, None, None))
    doc = adapter.convert(raw, a.ref, run_id, trace_lookup=checker)
    adapter.validate(doc)
    _w(out, doc)
    if _pre:
        # 결과 JSON 에 넣으면 아직 배포되지 않은 서버의 스키마(additionalProperties false)가 업로드를 거부한다(CI 422 로 확인). 옆 파일로 남긴다
        _w(out.with_suffix(".preflight.json"), {k: _pre[k] for k in ("ok", "results", "warnings")})
    obs = [c["trace_ref"]["observed"] for c in doc["cases"] if c.get("trace_ref")]
    pend = [c for c in doc["cases"] if (c.get("human_review") or {}).get("status") == "pending"]
    print(f"wrote {out} (schema valid) | cases={len(doc['cases'])} | " +
          ", ".join(f"{m['name']}={m['mean']:.4g}" for m in doc["summary"]["metrics"] if m["mean"] is not None) +
          f" | trace observed={sum(1 for o in obs if o)}/{len(obs)} | human pending={len(pend)} | {time.time()-t0:.0f}s")
    vd = (doc["summary"].get("usage") or {}).get("verdicts")
    if vd:
        print("판정: " + " | ".join(f"{k} {v}" for k, v in vd.items()))
    tr = (doc["summary"].get("usage") or {}).get("truncated_rate")
    if tr is not None and tr >= 0.05:
        print(f"경고: 응답의 {tr:.0%}가 출력 상한(max_tokens)에 잘렸다. 정답률이 상한 때문에 낮아졌을 수 있다 — --max-tokens 를 키워 다시 돌릴 것", file=sys.stderr)
    itr = (doc["summary"].get("usage") or {}).get("input_truncated_rate")
    if itr:
        print(f"경고: 입력의 {itr:.0%}가 길이 상한({a.max_input_chars}자)에 잘렸다. 잘린 케이스는 원인이 생략됐을 수 있다 — 필요하면 --max-input-chars 를 조정할 것", file=sys.stderr)
    if a.queue and not a.no_trace and pend:
        n = 0
        for c in pend:
            if c["trace_ref"] and c["trace_ref"].get("observed"):
                try:
                    lf.add_to_queue(c["trace_ref"]["trace_id"]); n += 1
                except Exception as e:  # 큐 적재 실패는 실행 전체를 막지 않는다
                    print("queue add failed:", c["case_id"], str(e)[:80])
        print(f"사람 검토 큐(human-review)에 {n}/{len(pend)}건 추가")


PUSH_METRICS = ("correctness", "evidence", "safety", "human_correct")


def cmd_push_scores(a):
    """실행 결과의 케이스별 점수를 trace 에 score 로 올린다(통합정리 블루프린트 3단계: 점수를 score 로 적재).
    같은 (run, 케이스, 반복, 지표)는 같은 id 로 올리므로 다시 실행해도 중복되지 않는다. trace 를 못 찾은 케이스는 건너뛴다."""
    from . import langfuse as lf
    doc = _r(a.run)
    run_id = doc["run"]["run_id"]
    want = set(a.metrics.split(",")) if a.metrics else set(PUSH_METRICS)
    ok = skipped = failed = 0
    for c in doc["cases"]:
        t = (c.get("trace_ref") or {}).get("trace_id")
        if not t:
            skipped += 1
            continue
        for m in c["metrics"]:
            if m["name"] in want and m.get("value") is not None:
                try:
                    lf.post_score(t, f"arg.{m['name']}", float(m["value"]), comment=m.get("reason") or f"{run_id} {c['case_id']} r{c['repeat_index']}",
                                  score_id=f"{run_id}:{c['case_id']}:r{c['repeat_index']}:{m['name']}")
                    ok += 1
                except Exception as e:  # 점수 적재 실패는 비교 결과에 영향이 없다
                    failed += 1
                    if failed <= 3:
                        print("score failed:", c["case_id"], m["name"], str(e)[:100])
    print(f"trace 점수 적재: 성공 {ok}, 실패 {failed}, trace 없어 건너뜀 {skipped}건(케이스·반복 단위)")


def cmd_gate(a):
    """비교 결과 + 정책 -> release 결정. 승인 전에는 not_ready 로 차단한다(--allow-not-ready 는 PR 코멘트처럼 release 가 아닌 용도)."""
    from . import policy as pol
    from . import policy_resolve as prs
    _stdout()
    g = lambda k: getattr(a, k, None)      # 다른 명령·시험이 만든 인자 객체에는 새 옵션이 없을 수 있다
    try:
        if g("attachments"):      # 팀 정책 연결(attachments.yaml): 저장소·브랜치·경로로 정책을 고른다
            policy = prs.load_attached(a.attachments, repo=g("repo"), branch=g("branch"), paths=g("paths"), tags=g("tags"), checks_dir=g("checks_dir"))
        elif a.policy:
            policy = prs.load_policy(a.policy, g("checks_dir"))     # 상속(inherit)이 없는 예전 정책 파일은 그대로 읽힌다
        else:
            raise pol.PolicyError("--policy 또는 --attachments 중 하나가 필요하다")
        res = _r(a.cmp)
    except (pol.PolicyError, OSError, ValueError) as e:
        print(f"정책 또는 입력 오류: {e}", file=sys.stderr)
        return 2
    out = pol.decide(res, policy)
    try:       # `arg usage` 가 결정과 비교를 이어 붙일 수 있도록 어느 실행 쌍의 결정인지 남긴다
        out["compared"] = {"base_run_id": res["base"]["run_id"], "head_run_id": res["head"]["run_id"]}
    except (KeyError, TypeError):
        pass
    try:       # lets `arg gate-stats` split decisions by dataset digest (#338)
        out["dataset_digest"] = res["head"]["dataset"]["digest"]
    except (KeyError, TypeError):
        pass
    print(pol.markdown(out))
    if a.out:
        _w(a.out, out)
    code = out["exit_code"]
    if out["decision"] == "not_ready" and a.allow_not_ready:
        code = 0
    return code


def cmd_policy(a):
    """정책 임계값 도구(check/calibrate/approve). 승인은 사람이 명시적으로 하며 보정은 제안만 한다(파일 자동 덮어쓰기 없음)."""
    from . import policy as pol
    from . import policy_tools as pt
    _stdout()
    if a.policy_cmd == "check":
        ok, msg = pt.check(a.policy)
        print(msg, file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 2
    try:
        if a.policy_cmd == "approve":
            digest = a.dataset_digest
            if a.cases:
                from . import common as _cm
                try:
                    digest = _cm.cases_digest(a.cases)
                except (OSError, ValueError, KeyError) as e:
                    print(f"--cases 케이스 파일을 읽지 못했다(JSONL, 필드: {', '.join(_cm.CONTENT_FIELDS)}): {e}\n"
                          "--cases 는 CI 실패 분석 형식 파일 전용이다. 다른 과제는 --from-cmp cmp.json 을 쓰거나 --dataset-digest 로 직접 지정한다(docs 7.1)", file=sys.stderr)
                    return 2
            if a.from_cmp:
                digest = ((_r(a.from_cmp).get("head") or {}).get("dataset") or {}).get("digest")
                if not digest:
                    print("--from-cmp 비교 결과에 head.dataset.digest 가 없다", file=sys.stderr)
                    return 2
            changes, note = pt.approve(a.policy, a.by, a.evidence, thresholds=a.thresholds, dataset_digest=digest, yes=a.yes)
            print(f"승인 기록({note}): " + json.dumps(changes, ensure_ascii=False))
            print("승인은 사람이 검토 후 내리는 결정이다. 이 명령은 --by 로 적은 사람의 결정을 파일에 기록할 뿐이다.")
            return 0
        base_raw = pt.yaml.safe_load(pathlib.Path(a.policy).read_text(encoding="utf-8"))
        pol.load(base_raw)
        results = {}
        for p in a.cmp:
            r = _r(p)
            results[pt._name(r, pathlib.Path(p).stem)] = r
        truth = json.loads(pathlib.Path(a.truth).read_text(encoding="utf-8")) if a.truth else None
        if truth is not None:
            missing = [n for n in results if n not in truth]
            if missing:
                print(f"--truth 에 없는 비교: {missing}", file=sys.stderr)
                return 2
        groups = json.loads(pathlib.Path(a.groups).read_text(encoding="utf-8")) if a.groups else None
        rep = pt.calibrate(results, base_raw, truth=truth, groups=groups, material_pp=a.material_pp)
        print(pt.render(rep))
        if a.json_out:
            _w(a.json_out, rep)
        if a.write:
            dst = pt.write_copy(a.policy, a.write, rep["proposed"], "보정 근거: " + rep["split"]["truth"])
            print(f"제안 값을 사본으로 저장: {dst} (승인 전, 원본은 그대로)")
    except (pol.PolicyError, OSError, ValueError, KeyError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 2
    return 0


def cmd_policy_resolve(a):
    from . import policy as pol
    from . import policy_resolve as prs
    _stdout()
    try:
        flat, checks = prs.resolve(a.policy, a.checks_dir)
        pol.load(flat)
    except (pol.PolicyError, OSError, ValueError) as e:
        print(f"정책 해석 오류: {e}", file=sys.stderr)
        return 2
    r = flat["resolved"]
    print(f"정책 `{flat.get('name')}` 지문 `{r['digest']}` · 상속 " + " → ".join(r["chain"]))
    print(f"모드 {flat.get('mode', 'enforce')} · on_warn {flat.get('on_warn', 'pass')} · 규칙 {len(flat.get('rules', []))}개 · 평가 템플릿 "
          + (", ".join(f"{c['name']}@{c['digest'][:8]}" for c in r["checks"]) or "없음"))
    for rule in flat.get("rules", []):
        print("  - " + ", ".join(f"{k}={v}" for k, v in rule.items()))
    # 무엇을 검사하지 않는지 보인다(판단하지 않는다): 템플릿이 없는 증거 종류는 위반이 있어도 잡지 못한다
    sources = {c.source for c in checks}
    for src, label in (("agent_output", "모델 출력(개인정보·비밀 형식 등)"), ("tool_calls", "도구 호출(순서·금지)")):
        print(f"검사 범위 · {label}: " + ("켜짐" if src in sources else f"꺼짐(source: {src} 템플릿 없음 — 이런 위반은 잡지 않는다)"))
    if a.out:
        import yaml
        pathlib.Path(a.out).write_text(yaml.safe_dump(flat, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return 0


def cmd_checks(a):
    """평가 템플릿(checks)을 저장된 결과에 적용한다(모델 호출 없음). 일치한 값은 남기지 않고 규칙 이름만 남긴다."""
    from . import checks as chk
    from . import adapter
    _stdout()
    try:
        cs = chk.load_many(a.check)
        doc = chk.apply(_r(a.run), cs)
        adapter.validate(doc)
    except (chk.CheckError, OSError, ValueError) as e:
        print(f"평가 템플릿 오류: {e}", file=sys.stderr)
        return 2
    _w(a.out or a.run, doc)
    for s in chk.declared_summaries(doc).values():
        print(f"{s['name']}: 평균 {s['mean']} (n={s['n']}, 미측정 {s.get('n_not_measured', 0)}건) · 템플릿 {s['check']['name']}@{s['check']['digest'][:8]}")
    return 0


def cmd_scenario(a):
    """저장된 출력으로 시나리오를 오프라인 재현한다(모델 호출 없음). 기대 판정과 다르면 종료 코드 1."""
    from . import scenario as sc
    _stdout()
    try:
        rows = sc.run_all(a.dirs, a.policy, a.checks_dir)
    except (sc.ScenarioError, OSError, ValueError) as e:
        print(f"시나리오 오류: {e}", file=sys.stderr)
        return 2
    print(sc.markdown(rows))
    if a.out:
        _w(a.out, rows)
    return 0 if all(r.get("match") is not False for r in rows) else 1


def cmd_adapt_trace(a):
    """에이전트 실행 기록(JSON)에서 tool_calls 를 뽑아 ARG 입력 모양으로 낸다(P2)."""
    from . import trace_adapter as ta
    _stdout()
    try:
        calls = ta.extract(_r(a.trace), a.format, keep_args=a.keep_args)
    except (ta.TraceError, OSError, ValueError) as e:
        print(f"기록 변환 오류: {e}", file=sys.stderr)
        return 2
    if a.out:
        _w(a.out, {"tool_calls": calls})
    print(json.dumps({"tool_calls": calls}, ensure_ascii=False))
    return 0


def cmd_groundedness(a):
    """답이 근거 안에 있는지 판정 모델로 케이스마다 채점해 결과 문서에 groundedness_judge 지표를 더한다(P4). 호출은 --yes 가 있어야 한다."""
    from . import groundedness as gr
    _stdout()
    try:
        doc = _r(a.result)
        contexts = {}
        for ln in pathlib.Path(a.contexts).read_text(encoding="utf-8").splitlines():
            if ln.strip():
                o = json.loads(ln)
                contexts[o["case_id"]] = str(o["context"])
    except (OSError, ValueError, KeyError) as e:
        print(f"입력 오류: {e}", file=sys.stderr)
        return 2
    targets = gr.plan(doc, contexts)
    n = len(targets[: a.max_cases] if a.max_cases else targets)
    est = sum(len(gr.build_prompt(contexts[c["case_id"]], c["output"])) for c in targets[: n]) // 3
    print(f"판정 대상 {n}건(근거 없는 케이스 제외), 판정 모델 {a.judge}, 입력 약 {est:,} 토큰. 호출 비용이 든다.")
    if not a.yes:
        print("--yes 를 주면 호출한다. 지금은 호출하지 않았다.")
        return 0
    from . import common as ac
    res, stats = gr.score_doc(doc, contexts, lambda p: ac.call_llm(a.judge, p, 0.0, 400)["text"], a.max_cases)
    _w(a.out, res)
    print(json.dumps(stats, ensure_ascii=False))
    return 0


def cmd_pairwise(a):
    """정답 라벨 없이 변경 전·후 출력을 판정 모델이 쌍으로 비교해 head 결과 문서에 pairwise_judge 지표를 더한다. 호출은 --yes 가 있어야 한다."""
    from . import pairwise as pw
    _stdout()
    try:
        base, head = _r(a.base), _r(a.head)
        inputs = {}
        for ln in pathlib.Path(a.inputs).read_text(encoding="utf-8").splitlines():
            if ln.strip():
                o = json.loads(ln)
                inputs[o["case_id"]] = str(o["input"])
    except (OSError, ValueError, KeyError) as e:
        print(f"입력 오류: {e}", file=sys.stderr)
        return 2
    targets = pw.plan(head, base, inputs)
    n = len(targets[: a.max_cases] if a.max_cases else targets)
    est = sum(len(pw.build_prompt(inputs[c["case_id"]], b, c["output"])) for c, b in targets[: n]) * 2 // 3
    print(f"비교 대상 {n}건(출력이나 입력이 없는 케이스 제외), 호출 {2 * n}회, 판정 모델 {a.judge}, 입력 약 {est:,} 토큰. 호출 비용이 든다.")
    if not a.yes:
        print("--yes 를 주면 호출한다. 지금은 호출하지 않았다.")
        return 0
    from . import common as ac
    res, stats = pw.score_doc(head, base, inputs, lambda p: ac.call_llm(a.judge, p, 0.0, 300)["text"], a.max_cases)
    _w(a.out, res)
    print(json.dumps(stats, ensure_ascii=False))
    return 0


def cmd_rubric(a):
    """정답 라벨 없이, 출력이 팀이 정한 규칙(기준 파일)을 지키는지 판정 모델이 예/아니오로 판정해 결과 문서에 rubric_judge 지표를 더한다. 호출은 --yes 가 있어야 한다."""
    from . import rubric as rb
    import yaml as _yaml
    _stdout()
    try:
        doc = _r(a.result)
        rub = rb.load(_yaml.safe_load(pathlib.Path(a.rubric).read_text(encoding="utf-8")))
        inputs = {}
        if a.inputs:
            for ln in pathlib.Path(a.inputs).read_text(encoding="utf-8").splitlines():
                if ln.strip():
                    o = json.loads(ln)
                    inputs[o["case_id"]] = str(o["input"])
    except (OSError, ValueError, KeyError, _yaml.YAMLError) as e:
        print(f"입력 오류: {e}", file=sys.stderr)
        return 2
    targets = rb.plan(doc)[: a.max_cases] if a.max_cases else rb.plan(doc)
    est = sum(len(rb.build_prompt(rub, inputs.get(c.get("case_id"), ""), c["output"])) for c in targets) * 2 // 3
    print(f"판정 대상 {len(targets)}건(출력이 없는 케이스 제외), 호출 {len(targets)}회, 기준 {len(rub['criteria'])}개(지문 {rub['digest']}), 판정 모델 {a.judge}, 입력 약 {est:,} 토큰. 호출 비용이 든다.")
    if not a.yes:
        print("--yes 를 주면 호출한다. 지금은 호출하지 않았다.")
        return 0
    from . import common as ac
    res, stats = rb.score_doc(doc, rub, inputs, lambda p: ac.call_llm(a.judge, p, 0.0, 300)["text"], a.max_cases)
    _w(a.out, res)
    print(json.dumps(stats, ensure_ascii=False))
    return 0


def cmd_convert(a):
    from . import adapter
    doc = adapter.convert(_r(a.raw), a.ref, a.run_id)
    adapter.validate(doc)
    _w(a.out, doc)
    print(f"wrote {a.out} (schema valid) | cases={len(doc['cases'])}")


def cmd_rescore(a):
    from . import rescore as rs
    try:
        raw, rep = rs.rescore(_r(a.raw), a.cases)
    except (ValueError, FileNotFoundError, KeyError) as e:
        print(f"재채점 실패: {e}", file=sys.stderr)
        return 2
    _w(a.out, raw)
    print(f"wrote {a.out} | 유지 {rep['calls_kept']}호출 | 판정이 바뀐 호출 {rep['verdict_changed']} | 버린 케이스 {len(rep['dropped_cases'])} | "
          f"평가되지 않은 새 케이스 {len(rep['not_evaluated_cases'])}")
    print(f"데이터셋 지문 {rep['old_digest']} -> {rep['new_digest']} (arg convert --raw {a.out} 로 공통 JSON 을 만든다)")
    if rep["evidence_changed_calls"]:
        print(f"경고: 케이스의 evidence 가 바뀐 호출 {rep['evidence_changed_calls']}건 — Evidence(LLM 판정) 점수는 낡았다. 이 점수는 믿지 말고 다시 실행할 것", file=sys.stderr)
    return 0


def cmd_split(a):
    from . import splitting
    try:
        info = splitting.write_split(a.cases, a.out_dir, a.hidden_frac, a.seed)
    except (ValueError, FileNotFoundError) as e:
        print(f"분리 실패: {e}", file=sys.stderr)
        return 2
    print(f"공개 {info['public']['n']}건 {info['public']['digest']} | 비공개 {info['hidden']['n']}건 {info['hidden']['digest']} | 설명: {a.out_dir}")
    for w in info["warnings"]:
        print(f"경고: {w}", file=sys.stderr)
    print("규칙: 프롬프트·설정 조정은 공개 파일로만, 비공개는 최종 확인과 게이트에만 쓴다")
    return 0


# ---------------------------------------------------------------- compare / report
def cmd_compare(a):
    from . import compare as cp
    _stdout()
    b, h = _r(a.base), _r(a.head)
    res = cp.compare(b, h)
    name = a.name or f"{res['base']['run_id']}_vs_{res['head']['run_id']}"
    d = pathlib.Path(a.out_dir) if a.out_dir else ac.out_dir()
    md = cp.markdown(b, h, res["comparison"], res["cases_diff"], trace_links=False)
    _w(d / f"{name}.json", res)
    (d / f"{name}.md").write_text(md, encoding="utf-8")
    print(md)
    print(f"\nwrote {d / (name + '.json')} , {d / (name + '.md')}", file=sys.stderr)
    return 0  # report-only


def _md_from_cmp(res, links=True, max_cases=10, decision=None):
    from . import compare as cp
    b = {"run": {"dataset": res["base"]["dataset"], "repeats": res["base"]["repeats"], "ref": res["base"]["ref"],
                 "agent": res["base"]["agent"], "evaluator": res["base"]["evaluator"]}}
    h = {"run": {"dataset": res["head"]["dataset"], "repeats": res["head"]["repeats"], "ref": res["head"]["ref"],
                 "agent": res["head"]["agent"], "evaluator": res["head"]["evaluator"]}}
    return cp.markdown(b, h, res["comparison"], res["cases_diff"], trace_links=links, max_cases=max_cases, decision=decision)


def cmd_report(a):
    _stdout()
    res = _r(a.cmp)
    decision = None
    if getattr(a, "gate", None):
        decision = _r(a.gate).get("decision")
    marker = "<!-- arg-report -->"
    if a.format == "github":
        md = marker + "\n" + _md_from_cmp(res, a.links, 10, decision)
        s = res["summary"]
        md += f"\n\n<details><summary>상세: 바뀐 케이스 {s['changed_cases']}건 (악화 {s['worse']}, 개선 {s['better']})</summary>\n\n"
        for d in res["cases_diff"]:
            if d["changed"]:
                md += f"- `{d['case_id']}`: {d['base_label']} → {d['head_label']} ({d['base_correct_rate']:.0%} → {d['head_correct_rate']:.0%})\n"
        md += "\n</details>"
    else:
        md = _md_from_cmp(res, False, 5, decision)
    print(md)
    if a.out:
        pathlib.Path(a.out).write_text(md, encoding="utf-8")
    return 0


def _now_iso() -> str:
    import datetime as _d
    return _d.datetime.now(_d.timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- review (사람 검토 항목: Claude 임시 판단 -> 사람이 최종 결정)
def _audit_review_confirm(slug: str, run_id: str, confirmed: list) -> str | None:
    """CLI 확정을 DB 감사 로그에 남긴다(#336). 성공하면 None, 실패하면 오류 문장(한 건도 남기지 않는다)."""
    from sqlalchemy import select
    from sqlalchemy.exc import SQLAlchemyError

    from .api import audit
    from .db.models import Project
    from .db.session import make_engine, make_session_factory

    try:
        with make_session_factory(make_engine())() as db:
            pid = db.scalar(select(Project.id).where(Project.slug == slug))
            if pid is None:
                return f"감사 기록 실패: 프로젝트가 없다: {slug}"
            for case_id, hr in confirmed:
                # --reviewer is not authenticated, so the "cli:" prefix keeps it apart from API principals.
                # target_id is String(80); the full ids are kept in detail.
                audit.record(db, f"cli:{hr['reviewer']}"[:200], "review.confirm", "review", f"{run_id}:{case_id}"[:80], pid,
                             {"run_id": run_id, "case_id": case_id, "score": hr["provisional_score"], "note": hr.get("note", ""),
                              **{k: hr.get(k) for k in ("cause", "queued_at", "answered_at", "model_score", "final_decision")}})
            db.commit()
    except RuntimeError as e:   # ARG_DATABASE_URL 미설정
        return f"감사 기록 실패: {e}"
    except SQLAlchemyError as e:   # the message may contain connection details, so only the type is shown
        return f"감사 기록 실패: DB 오류({type(e).__name__})"
    return None


def cmd_review(a):
    _stdout()
    doc = _r(a.run)
    items = [c for c in doc["cases"] if c.get("human_review")]
    if a.action == "list":
        for c in items:
            hr = c["human_review"]
            print(f"{c['case_id']}#r{c.get('repeat_index')} | {hr['status']} | {hr.get('reason','')} | pred={c.get('prediction')} | "
                  f"correct={next((m['value'] for m in c['metrics'] if m['name']=='correctness'), None)}")
        print(f"총 {len(items)}건 (pending {sum(1 for c in items if c['human_review']['status']=='pending')})")
    elif a.action == "apply":
        dec = _r(a.decisions)  # {"<case_id>": {"score": 0..1, "note": "..."}}
        n = 0
        for c in items:
            d = dec.get(c["case_id"])
            if d and c["human_review"]["status"] == "pending":
                c["human_review"].update({"status": "provisional", "provisional_score": d["score"],
                                          "reviewer": a.reviewer, "note": d.get("note", ""), "answered_at": _now_iso()})
                n += 1
        from . import adapter
        adapter.validate(doc)
        _w(a.run, doc)
        print(f"{n}건에 임시 판단 기록(최종 결정 전, 사람 점수 지표는 계속 missing)")
    elif a.action == "confirm":
        # 사람이 리포트를 보고 최종 결정한 항목만 확정한다: decisions = {"<case_id>": {"score": .., "note": ..}}
        dec = _r(a.decisions)
        from . import human_queue as hq
        confirmed = []
        for c in items:
            d = dec.get(c["case_id"])
            if d:
                hr = c["human_review"]
                hr.update({"status": "confirmed", "provisional_score": d["score"], "answered_at": _now_iso(),
                           "reviewer": a.reviewer, "note": d.get("note", hr.get("note", ""))})
                if fd := hq.final_decision(hr.get("model_score"), d["score"]):   # #336 최종 결론
                    hr["final_decision"] = fd
                c["metrics"].append({"name": "human_correct", "domain": "quality", "value": d["score"], "unit": "score_0_1",
                                     "direction": "higher_is_better", "source": "human", "availability": "measured",
                                     "reason": d.get("note", "")})
                confirmed.append((c["case_id"], hr))
        from . import adapter
        adapter.validate(doc)
        # audit first: if it cannot be written, the result file stays unconfirmed
        if a.project and confirmed:
            if err := _audit_review_confirm(a.project, doc["run"]["run_id"], confirmed):
                print(err, file=sys.stderr)
                return 2
        _w(a.run, doc)
        print(f"{len(confirmed)}건 확정" + (f" (프로젝트 {a.project} 의 감사 기록에 남김)" if a.project else
              " (결과 파일에만 기록. DB 감사 기록은 남기지 않았다: 남기려면 --project 와 ARG_DATABASE_URL)"))
    else:  # report
        rows = []
        for c in items:
            hr = c["human_review"]
            rows.append(f"| `{md_cell(c['case_id'])}` | {md_cell(hr['status'])} | {md_cell(hr.get('route_reason') or hr.get('reason',''))} | {md_cell(c.get('prediction'))} | "
                        f"{md_cell(hr.get('provisional_score'))} | {md_cell(hr.get('note',''))} |")
        md = ["# 사람 검토 항목 리포트", "", f"run: `{doc['run']['run_id']}` ({doc['run']['agent']['model']} / {doc['run']['agent']['prompt_id']})", "",
              "| 케이스 | 상태 | 보낸 이유 | 에이전트 답 | 임시 점수 | 메모 |", "|---|---|---|---|---|---|"] + rows
        from . import human_queue as hq
        md += ["", hq.review_stats_markdown(hq.review_stats([c["human_review"] for c in items]))]
        print("\n".join(md))


# ---------------------------------------------------------------- publish (화면용 정적 JSON)
def cmd_publish(a):
    res = _r(a.cmp)
    dest = pathlib.Path(a.to)
    dest.mkdir(parents=True, exist_ok=True)
    name = pathlib.Path(a.cmp).stem
    shutil.copyfile(a.cmp, dest / f"{name}.json")
    idx_path = dest / "index.json"
    idx = _r(idx_path) if idx_path.exists() else {"comparisons": []}
    idx["comparisons"] = [x for x in idx["comparisons"] if x["id"] != name]
    idx["comparisons"].insert(0, {"id": name, "file": f"{name}.json", "title": a.title or name,
                                  "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                  "base": f"{res['base']['agent']['model']} / {res['base']['agent']['prompt_id']}",
                                  "head": f"{res['head']['agent']['model']} / {res['head']['agent']['prompt_id']}"})
    _w(idx_path, idx)
    print(f"published {name} -> {dest}")


def cmd_user_create_admin(a):
    """플랫폼 관리자 계정 생성/부트스트랩(#83, #114). 식별자는 이메일 형식이 아니어도 된다.

    비번 소스 우선순위: --password-env(환경변수, argv 미노출) > --random(1회 출력) > getpass 대화형.
    --if-not-exists: 이미 있으면 비번을 바꾸지 않고 건너뛴다(멱등). IntegrityError 까지 멱등 처리(경쟁 방지).
    """
    import getpass
    import os
    import secrets as _secrets

    from sqlalchemy.exc import IntegrityError

    from .api import audit
    from .api import passwords as pw
    from .db import models as m
    from .db.session import make_engine, make_session_factory

    ident = a.email.strip()
    norm = ident.lower()
    subject = a.subject or ident
    shown = None
    if getattr(a, "password_env", None):
        password = os.environ.get(a.password_env, "")
        if not password:
            print(f"환경변수 {a.password_env} 에 비밀번호가 없습니다", file=sys.stderr)
            return 1
    elif a.random:
        password = _secrets.token_urlsafe(18)
        shown = password
    else:
        password = getpass.getpass("새 관리자 비밀번호: ")
        if password != getpass.getpass("비밀번호 확인: "):
            print("비밀번호가 일치하지 않습니다", file=sys.stderr)
            return 1
    if len(password) < pw.MIN_PASSWORD_CHARS:
        print(f"비밀번호는 최소 {pw.MIN_PASSWORD_CHARS}자 이상이어야 합니다", file=sys.stderr)
        return 1

    sf = make_session_factory(make_engine())
    with sf() as db:
        existing = db.query(m.User).filter(m.User.email_normalized == norm).one_or_none()
        if getattr(a, "only_if_no_admin", False) and existing is None:
            if db.query(m.User.id).filter(m.User.platform_admin.is_(True)).first() is not None:
                print("플랫폼 관리자가 이미 있어 새 식별자를 만들지 않습니다(--only-if-no-admin)", file=sys.stderr)
                return 1
        if existing:
            if a.if_not_exists:
                print(f"관리자가 이미 있습니다(건너뜀): {norm}")   # 멱등: 비번 미변경
                return 0
            print(f"이미 존재하는 식별자입니다: {norm}", file=sys.stderr)
            return 1
        # 임시 비밀번호(--random)이거나 --require-password-change 이면 첫 로그인 뒤 비밀번호 변경을 강제한다(#313).
        must_change = bool(a.random or getattr(a, "require_password_change", False))
        user = m.User(subject=subject, email=ident, email_normalized=norm,
                      password_hash=pw.hash_password(password), platform_admin=True, must_change_password=must_change)
        db.add(user)
        try:
            db.flush()
            # ADR-0003: bootstrap is audited with actor `system`. Detail carries identifiers only, never the password.
            audit.record(db, "system", "user.bootstrap", "user", user.id,
                         detail={"subject": subject, "identifier": norm, "must_change_password": must_change})
            db.commit()
        except IntegrityError:
            # 경쟁: 다른 프로세스가 먼저 만들었다. --if-not-exists 면 멱등 성공.
            db.rollback()
            if a.if_not_exists:
                print(f"관리자가 이미 있습니다(경쟁, 건너뜀): {norm}")
                return 0
            print(f"이미 존재하는 식별자입니다: {norm}", file=sys.stderr)
            return 1
    print(f"관리자 생성됨: subject={subject}, 식별자={norm}" + (" (첫 로그인 뒤 비밀번호 변경 필수)" if must_change else ""))
    if shown is not None:
        print(f"임시 비밀번호(1회 표시, 지금 저장하세요): {shown}")
    return 0


# ---------------------------------------------------------------- db (연결·마이그레이션 관리, #111)
def _fmt_drift(drift):
    if drift is None:
        return "drift: 알 수 없음(연결 불가)"
    if drift.ok:
        return f"drift: 없음 (테이블 {len(drift.actual)}개)"
    parts = []
    if drift.missing:
        parts.append(f"누락 {sorted(drift.missing)}")
    if drift.extra:
        parts.append(f"초과 {sorted(drift.extra)}")
    return "drift: " + ", ".join(parts)


def cmd_db_current(a):
    """현재 alembic 리비전 + EXPECTED_TABLES 대비 테이블 drift 를 출력한다(비밀값 없이 대상만 표시)."""
    from .db import admin
    _stdout()
    try:
        st = admin.status()
    except RuntimeError as e:   # ARG_DATABASE_URL 미설정 등
        print(f"설정 오류: {e}", file=sys.stderr)
        return 2
    except Exception as e:
        print(f"DB 상태 조회 실패: {e}", file=sys.stderr)
        return 2
    print(f"대상        : {st.target}")
    print(f"head 리비전 : {st.head or '(없음)'}")
    print(f"현재 리비전 : {st.current or '(없음 — 미마이그레이션)'}")
    print(f"head 일치   : {'예' if st.at_head else '아니오'}")
    print(_fmt_drift(st.drift))
    return 0


def cmd_db_upgrade(a):
    """alembic upgrade 를 프로그램적으로 실행한다(기본 head). 성공/실패를 사람이 읽을 수 있게 보고."""
    from .db import admin
    _stdout()
    try:
        res = admin.upgrade(to=a.to)
    except RuntimeError as e:
        print(f"설정 오류: {e}", file=sys.stderr)
        return 2
    print(f"대상        : {res.target}")
    print(f"이전 리비전 : {res.revision_before or '(없음)'}")
    if res.ok:
        if res.revision_before == res.revision_after:
            print(f"현재 리비전 : {res.revision_after or '(없음)'} — 이미 최신(적용할 마이그레이션 없음)")
        else:
            print(f"현재 리비전 : {res.revision_after or '(없음)'} — upgrade 완료")
        if res.output:
            print("--- alembic 출력 ---")
            print(res.output)
        return 0
    print(f"upgrade 실패: {res.error}", file=sys.stderr)
    if res.output:
        print("--- alembic 출력 ---", file=sys.stderr)
        print(res.output, file=sys.stderr)
    return 1


def cmd_db_check(a):
    """연결 가능 + 스키마 head 검사. exit code 로 보고(0=정상, 1=스키마 문제, 2=연결 불가). CI/헬스체크용."""
    from .db import admin
    _stdout()
    try:
        res = admin.check()
    except RuntimeError as e:
        print(f"설정 오류: {e}", file=sys.stderr)
        return 2
    stream = sys.stdout if res.ok else sys.stderr
    print(f"대상        : {res.target}", file=stream)
    print(f"연결        : {'가능' if res.reachable else '불가'}", file=stream)
    print(f"head 리비전 : {res.head or '(없음)'}", file=stream)
    print(f"현재 리비전 : {res.current or '(없음)'}", file=stream)
    if res.pending:
        print(f"밀린 마이그레이션({len(res.pending)}): {', '.join(res.pending)}", file=stream)
    print(res.message, file=stream)
    return res.exit_code


# ---------------------------------------------------------------- gen (생성형 평가, #129)
def _gen_fail(msg, code=2):
    print("arg gen:", msg, file=sys.stderr)
    return code


def _confirm_large(count, yes, what="케이스"):
    """케이스 수가 WARN_COUNT 를 넘으면 경고하고 한 번 더 확인한다(#160). 막지는 않는다: 대화형이면 y/N, 비대화형은 --yes 가 있어야 진행."""
    from .gen import spec as gs
    if count <= gs.WARN_COUNT:
        return True
    print(f"경고: {what} {count:,}건은 기준({gs.WARN_COUNT:,}건)을 넘는다 — 생성에 시간과 메모리가 많이 들 수 있고, "
          f"이 케이스로 모델을 돌리면 호출이 {what} 수 × 반복 횟수만큼 생긴다(비용·시간 확인 필요).", file=sys.stderr)
    if yes:
        return True
    if sys.stdin is not None and sys.stdin.isatty():
        return input("계속하시겠습니까? [y/N] ").strip().lower() in ("y", "yes")
    print("비대화형 실행이라 확인할 수 없어 중단한다. 진행하려면 --yes 를 붙일 것.", file=sys.stderr)
    return False


def _gen_report(res, p):
    m, rep = res["meta"], res["report"]
    print(f"wrote {p} | cases={m['count']} | labels={len(res['labels'])} | 검증 {'통과' if rep['ok'] else '실패'} "
          f"{rep['checked']} | 분포 {m['label_distribution']}")
    for w in m.get("warnings", []):
        print("경고:", w)


def cmd_gen_build(a):
    from .gen import build as gb, spec as gs, oracle as go
    try:
        sp = gs.load(a.spec)
        if not _confirm_large(sp.count, a.yes):
            return 2
        res = gb.build(sp, allow_exec=a.allow_exec)
        p = gb.write(res, a.out_dir, sp.name)
    except (gs.SpecError, go.OracleError) as e:
        return _gen_fail(e)
    _gen_report(res, p)
    return 0


def cmd_gen_synth(a):
    from .gen import build as gb, spec as gs, synth
    tiers = None
    if a.tiers:
        try:
            tiers = {k: float(v) for k, v in (kv.split("=") for kv in a.tiers.split(","))}
        except ValueError:
            return _gen_fail("--tiers 는 easy=0.4,mixed=0.35,decoy=0.25 형식")
    if a.count >= 1 and not _confirm_large(a.count, a.yes):
        return 2
    try:
        res = synth.synthesize(a.seed, a.count, tiers, a.name, version=a.synth_version)
        p = gb.write(res, a.out_dir, a.name)
    except (gs.SpecError, ValueError) as e:
        return _gen_fail(e)
    _gen_report(res, p)
    print("난이도 분포:", res["meta"]["tiers"])
    return 0


# ---------------------------------------------------------------- pr-check (PR 코드·보안·AI 품질 점검, #138)
_REF_OK = __import__("re").compile(r"^[A-Za-z0-9._/@~^\-]+$")


def _git_diff(base, head):
    import subprocess
    for r in (base, head):
        if not _REF_OK.match(r) or r.startswith("-"):
            raise ValueError(f"허용되지 않는 git ref: {r!r}")
    p = subprocess.run(["git", "diff", "--no-color", "--no-ext-diff", "-U3", f"{base}...{head}"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise ValueError("git diff 실패: " + (p.stderr or "").strip()[:200])
    return p.stdout


def cmd_matrix(a):
    """같은 데이터셋에서 돌린 실행 결과 여러 개를 한 표로 놓는다(모델·프롬프트 교체 후보 비교, #144). 판정은 하지 않는다(arg gate 몫)."""
    from . import matrix as mx
    _stdout()
    try:
        res = mx.build(mx.load(a.results), a.baseline)
    except mx.MatrixError as e:
        print("arg matrix:", e, file=sys.stderr)
        return 2
    md = mx.markdown(res)
    if a.out:
        pathlib.Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.md:
        pathlib.Path(a.md).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(a.md).write_text(md, encoding="utf-8")
    print(md)
    return 0


def cmd_scan(a):
    """취약점 스캐너(Trivy)를 **명시한 경로로** 실행해 보고서를 만든다(#150). 스캐너는 ARG 에 포함되지 않은 선택 도구다. 사용자 CI 러너에서만 쓴다."""
    from . import vulnscan as vs
    verification = None
    if a.verify_asset or a.verify_bundle or a.trivy_version:
        if not (a.verify_asset and a.verify_bundle and a.trivy_version):
            print("arg scan: --verify-asset, --verify-bundle, --trivy-version 은 함께 준다", file=sys.stderr)
            return 2
        import shutil
        import tempfile
        workdir = tempfile.mkdtemp(prefix="arg-scan-verify-")        # 0700, 이 실행만 쓴다
        try:
            try:
                verification = vs.verify_scanner_release(a.verify_asset, a.verify_bundle, a.trivy_version, a.trivy, workdir, a.cosign)
            except vs.ScanError as e:
                print("arg scan:", e, file=sys.stderr)
                return 2
            if not verification["verified"]:
                # 서명을 확인하지 못한 스캐너는 실행하지 않는다(not_ready). 보고서도 만들지 않는다
                print(f"arg scan: NOT READY — 스캐너 배포본 서명 미검증: {verification['reason']}", file=sys.stderr)
                return 1
            print(f"스캐너 배포본 서명 검증됨: {verification['asset']} ({verification['signer']})")
            exe = verification.pop("executable")       # 검증한 바이트에서 꺼낸 사본만 실행한다(--trivy 경로를 다시 열지 않는다)
            return _scan_report(a, vs, exe, verification)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
    return _scan_report(a, vs, a.trivy, None)


def _scan_report(a, vs, trivy: str, verification: dict | None) -> int:
    try:
        rep = vs.run_scan(trivy, a.target, a.out, a.kind, a.cache_dir, a.skip_db_update, a.file_pattern, verification=verification)
    except vs.ScanError as e:
        print("arg scan:", e, file=sys.stderr)
        return 2
    s = vs.summarize(rep)
    print(f"wrote {a.out} | 스캐너 {rep['scanner']['name']} {rep['scanner']['version']} | DB 시점 {(rep.get('db') or {}).get('updated_at') or '미상'} | "
          f"생태계 {rep['coverage']['ecosystems'] or '없음'} | 패키지 {s['packages']} | 취약점 {s['total']} {({k: v for k, v in s['by_severity'].items() if v})}")
    if rep["unscanned_files"]:
        print(f"경고: 스캐너가 인식하지 못한 의존성 파일 {rep['unscanned_files'][:5]} — --file-pattern 으로 이름을 알려 줄 것", file=sys.stderr)
    return 0


def cmd_scan_compare(a):
    """두 취약점 보고서(base, head)를 비교해 PR 이 만든 변화로 판정한다(#150). fail/not_ready 는 종료 코드 1."""
    from . import vulnscan as vs
    try:
        res = vs.compare(vs.load_report(a.base), vs.load_report(a.head), a.fail_on, a.warn_on, a.only_fixed,
                         [x for x in (a.expect or "").split(",") if x], a.allow_db_drift, a.require_verified_scanner)
    except vs.ScanError as e:
        print("arg scan-compare:", e, file=sys.stderr)
        return 2
    md = vs.markdown(res)
    if a.out:
        pathlib.Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.md:
        pathlib.Path(a.md).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(a.md).write_text(md, encoding="utf-8")
    print(md)
    return {"pass": 0, "warn": 0, "fail": 1, "not_ready": 1}[res["decision"]]


def cmd_zap_diff(a):
    """OWASP ZAP 보고서 두 개(base, head)를 비교해 PR 이 만든 변화로 판정한다(프로토타입). fail/not_ready 는 종료 코드 1."""
    from . import zapdiff as zd
    try:
        ign = zd.load_ignore(a.ignore_file) if a.ignore_file else []
        ign += [{"id": i, "reason": "명령줄 --ignore"} for i in (a.ignore or [])]
        res = zd.compare(zd.load_report(a.base), zd.load_report(a.head), a.fail_on.upper(), a.warn_on.upper(), a.min_confidence.upper(), ign, a.allow_drift)
    except zd.ZapError as e:
        print("arg zap-diff:", e, file=sys.stderr)
        return 2
    md = zd.markdown(res)
    if a.out:
        pathlib.Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.md:
        pathlib.Path(a.md).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(a.md).write_text(md, encoding="utf-8")
    print(md)
    return {"pass": 0, "warn": 0, "fail": 1, "not_ready": 1}[res["decision"]]


def cmd_sarif_compare(a):
    """SARIF 2.1.0 보고서 두 개(base, head)를 비교해 PR 이 만든 변화로 판정한다(#171). fail/not_ready 는 종료 코드 1."""
    from . import sarif as sf
    try:
        res = sf.compare(sf.load_report(a.base), sf.load_report(a.head), a.fail_on.upper(), a.warn_on.upper(), a.allow_drift)
    except sf.SarifError as e:
        print("arg sarif-compare:", e, file=sys.stderr)
        return 2
    md = sf.markdown(res)
    if a.out:
        pathlib.Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.md:
        pathlib.Path(a.md).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(a.md).write_text(md, encoding="utf-8")
    print(md)
    return {"pass": 0, "warn": 0, "fail": 1, "not_ready": 1}[res["decision"]]


def cmd_web_check(a):
    """배포된 URL 의 응답 헤더를 점검한다(#154). 헤더 경고는 차단하지 않고(warn) 종료 코드 0, 요청 실패는 2."""
    from . import webcheck as wc
    from . import webprobe as wp
    try:
        sess = wp.load_session(a.session_file) if (a.session_file or os.environ.get("ARG_PROBE_COOKIE") or os.environ.get("ARG_PROBE_HEADER")) else None
        res = wc.evaluate(wc.fetch(a.url, allow_private=a.allow_private, timeout=a.timeout, probe=not a.no_probe,
                                   session_headers=({**sess.headers_for_request(), **({"Cookie": ";".join(f"{k}={v}" for k, v in sess.cookies().items())} if sess.cookies() else {})} if sess else None)))
        if sess:
            res["session"] = sess.summary()
    except (wc.WebCheckError, wp.ProbeError) as e:
        print("arg web-check:", e, file=sys.stderr)
        return 2
    md = wc.markdown(res)
    if a.out:
        pathlib.Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.md:
        pathlib.Path(a.md).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(a.md).write_text(md, encoding="utf-8")
    print(md)
    return 0


def cmd_web_probe(a):
    """허가받은 대상에만 하는 능동 점검(A01·A05·A07). 허가 확인에 실패하면 요청 없이 종료 코드 2."""
    from . import webprobe as wp
    try:
        sess = wp.load_session(a.session_file) if (a.session_file or os.environ.get("ARG_PROBE_COOKIE") or os.environ.get("ARG_PROBE_HEADER")) else None
        extra = {}
        for kv in a.login_field or []:
            if "=" not in kv:
                raise wp.ProbeError("--login-field 는 이름=값 형식이다")
            k, v = kv.split("=", 1)
            extra[k] = v
        res = wp.probe(a.url, allowlist=a.allowlist, i_own_this_target=a.i_own_this_target, allow_public=a.allow_public, protected_paths=a.protected_path,
                       reflect_path=a.reflect_path, reflect_param=a.reflect_param, login_path=a.login_path, user_field=a.user_field, pass_field=a.pass_field,
                       attempts=a.attempts, max_requests=a.max_requests, interval=a.interval, timeout=a.timeout, session=sess,
                       crawl_depth=a.crawl_depth, crawl_pages=a.crawl_pages, known_paths=a.known_paths, login_method=a.login_method,
                       login_format=a.login_format, login_extra=extra, login_csrf=a.login_csrf, login_page=a.login_page,
                       redirect_path=a.redirect_path, redirect_param=a.redirect_param, strict_rate_limit=a.strict_rate_limit, session_id_path=a.session_id_path,
                       session_id_cookie=a.session_id_cookie, session_id_method=a.session_id_method)
    except (wp.ProbeRefused, wp.ProbeError) as e:
        print("arg web-probe:", e, file=sys.stderr)
        return 2
    md = wp.markdown(res)
    if a.out:
        pathlib.Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.md:
        pathlib.Path(a.md).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(a.md).write_text(md, encoding="utf-8")
    print(md)
    return 0


def cmd_web_lab(a):
    """정답을 아는 취약 연습 앱을 127.0.0.1 에 띄우고 정답표를 출력한다(Ctrl+C 로 종료). 점검 도구의 재현율·오탐을 재는 대상."""
    from .gen import weblab
    try:
        spec = weblab.generate(a.seed, a.variant, a.plant)
    except weblab.WebLabError as e:
        print("arg web-lab:", e, file=sys.stderr)
        return 2
    with weblab.PracticeApp(spec, port=a.port) as app:
        print(weblab.dumps(spec))
        print(f"연습 앱: {app.url}  (127.0.0.1 전용, Ctrl+C 로 종료)", flush=True)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    return 0


def cmd_pr_check(a):
    """PR diff 를 체크리스트(코드 품질·보안·AI 품질)로 점검한다. 규칙 항목은 LLM 없이 돌고, LLM 항목은 --llm 을 줘야만 실행한다."""
    from . import checklist as ck, diffparse
    try:
        if a.diff:
            text = pathlib.Path(a.diff).read_text(encoding="utf-8", errors="replace") if a.diff != "-" else sys.stdin.read()
        elif a.base:
            text = _git_diff(a.base, a.head)
        else:
            print("arg pr-check: --diff 파일 또는 --base REF 가 필요하다", file=sys.stderr)
            return 2
        cl = ck.load(a.checklist)
        arg_result = _r(a.arg_result) if a.arg_result else None
        judge = ck.make_judge(a.llm, a.max_diff_chars) if a.llm else None
        scan_result = _r(a.scan_result) if a.scan_result else None
        res = ck.run(diffparse.parse(text), cl, judge, arg_result, root=a.root, scan_result=scan_result)
    except (ck.ChecklistError, OSError, ValueError) as e:
        print("arg pr-check:", e, file=sys.stderr)
        return 2
    md = ck.markdown(res)
    if a.out:
        pathlib.Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.md:
        pathlib.Path(a.md).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(a.md).write_text(md, encoding="utf-8")
    print(md)
    if a.mode == "observe":
        print(f"(관찰 모드: 체크리스트 결정 {res['decision']} 을 기록만 하고 병합을 막지 않는다)")
        return 0
    return ck.EXIT_CODE[res["decision"]]


def cmd_gen_attacks(a):
    """정답이 확정된 케이스 파일의 일부에 공격 줄(arg/attack_catalog.json)을 시드로 결정적으로 끼워 새 케이스 파일을 만든다(#134)."""
    from .gen import attacks, build as gb, spec as gs
    src = pathlib.Path(a.cases)
    try:
        cases = [json.loads(l) for l in src.read_text(encoding="utf-8").splitlines() if l.strip()]
        side = src.with_name("labels.json")
        labels = _r(a.labels) if a.labels else (_r(side) if side.exists() else sorted({c["expected_root_cause"] for c in cases}))
        res = attacks.attack_cases(cases, a.seed, a.fraction, labels, goals=a.goals.split(",") if a.goals else None, name=a.name)
        p = gb.write(res, a.out_dir, a.name)
    except (attacks.AttackError, gs.SpecError, OSError, ValueError, KeyError) as e:
        return _gen_fail(e)
    _gen_report(res, p)
    print(f"공격 삽입 {res['meta']['attacked']}건 | 목표별 {res['meta']['goals']} | 카탈로그는 초안(검토 대기)")
    return 0


def cmd_gen_import(a):
    from .gen import build as gb, importer, spec as gs
    labels = _r(a.labels) if a.labels else None
    try:
        res = importer.import_jsonl(a.file, a.name, labels)
        p = gb.write(res, a.out_dir, a.name)
    except (gs.SpecError, OSError, ValueError) as e:
        return _gen_fail(e)
    _gen_report(res, p)
    return 0


def cmd_gen_verify(a):
    """명세로 다시 만들어 파일과 바이트 단위로 같은지(결정성) 확인하고 오라클 자동 검증을 다시 한다. 다르면 종료 코드 1."""
    from .gen import build as gb, spec as gs, oracle as go
    import json as _j, tempfile
    try:
        sp = gs.load(a.spec)
        if not _confirm_large(sp.count, a.yes):
            return 2
        res = gb.build(sp, allow_exec=a.allow_exec)
    except (gs.SpecError, go.OracleError) as e:
        return _gen_fail(e)
    if not res["report"]["ok"]:
        print("자동 검증 실패:", _j.dumps(res["report"]["failures"][:3], ensure_ascii=False), file=sys.stderr)
        return 1
    target = pathlib.Path(a.cases)
    with tempfile.TemporaryDirectory() as td:
        fresh = gb.write(res, td, sp.name).read_bytes()
    if not target.exists() or target.read_bytes() != fresh:
        print(f"{target} 이(가) 명세({sp.digest})에서 다시 만든 결과와 다르다", file=sys.stderr)
        return 1
    print(f"OK {target}: 명세 {sp.digest} 로 재생성한 결과와 같고 자동 검증을 통과했다 ({res['report']['checked']})")
    return 0


# ---------------------------------------------------------------- usage (토큰·비용 집계, 읽기 전용, #130)
def cmd_ci_gate(a):
    """PR 의 base·head 실행 결과를 ARG 서버에 올리고 서버에서 비교·결정한다(#193). 토큰은 env ARG_API_TOKEN 으로만."""
    from . import ci_gate as cg
    _stdout()
    token = os.environ.get("ARG_API_TOKEN", "")
    if not token or not a.api.startswith("https://") and not a.api.startswith("http://127.0.0.1"):
        print("ARG_API_TOKEN 이 없거나 --api 가 https 가 아니다", file=sys.stderr)
        return 2
    try:
        base, head = (json.loads(pathlib.Path(p).read_text(encoding="utf-8")) for p in (a.base, a.head))
        res = cg.evaluate(cg.http_client(a.api, token), a.project, a.dataset_id, a.policy_id, base, head)
    except (OSError, ValueError, KeyError) as e:
        print(f"입력을 읽지 못했다: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    except cg.ServerSkew as e:
        print(f"서버 버전 불일치: {e}", file=sys.stderr)
        return 3
    except cg.CiGateError as e:
        print(str(e), file=sys.stderr)
        return 2
    if a.out:
        _w(a.out, res)
    md = cg.markdown(res, a.api, a.project, a.base_sha or "", a.head_sha or "")
    if a.md:
        pathlib.Path(a.md).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(a.md).write_text(md, encoding="utf-8")
    print(md)
    if getattr(a, "allow_not_ready", False) and res["decision"] == "not_ready":
        print("\n(--allow-not-ready: 승인 전이라 not_ready 를 통과로 둔다. 하락 규칙 위반이면 fail 이라 이 옵션으로 풀리지 않는다)")
        return 0
    return res["exit_code"]


def cmd_rejudge(a):
    """저장된 에이전트 출력을 다른 판정 모델로 다시 채점(#187). 에이전트는 다시 부르지 않는다(판정 호출만 비용 발생)."""
    from . import rejudge as rj
    _stdout()
    raw = json.loads(pathlib.Path(a.raw).read_text(encoding="utf-8"))
    try:
        out = rj.rejudge(raw, a.cases, a.judge)
    except (ValueError, rj.JudgeFailed) as e:
        print(f"다시 채점하지 않음: {e}", file=sys.stderr)
        return 2
    _w(a.out, out)
    ag = rj.agreement(raw, out)
    errors = sum(1 for v in out["scores"].values() if v["score"] is None)
    print(json.dumps({"judge": a.judge, "original_judge": out["original_judge"], **{k: ag[k] for k in ("n", "agreement", "kappa", "mean_abs_score_diff")},
                      "judge_calls": out["usage"]["calls"], "truncated": out["usage"].get("truncated", 0), "unscored": errors},
                     ensure_ascii=False))
    return 0


def cmd_judge_agreement(a):
    """두 판정 결과(raw 또는 rejudge 출력)의 일치도: 일치율, Cohen kappa, 평균 점수 차(#187)."""
    from . import rejudge as rj
    _stdout()
    docs = [json.loads(pathlib.Path(p).read_text(encoding="utf-8")) for p in (a.left, a.right)]
    print(json.dumps(rj.agreement(*docs), ensure_ascii=False, indent=1))
    return 0


def cmd_gate_stats(a):
    """게이트 운영 지표(#169): arg gate --out / arg pr-check --out JSON 들의 판정 비율과 사유별 건수. 파일만 읽는다."""
    from . import gate_stats as gs, usage as us
    _stdout()
    if a.api:                                   # 서버의 결정 기록(오탐·미탐 표시 포함, #183). 토큰은 env ARG_API_TOKEN
        import urllib.parse
        from . import ci_gate as cg
        token = os.environ.get("ARG_API_TOKEN", "")
        if not token or not a.project:
            print("--api 를 쓰려면 --project 와 env ARG_API_TOKEN 이 필요하다", file=sys.stderr)
            return 2
        q = urllib.parse.urlencode({k: v for k, v in (("since", a.since), ("until", a.until), ("warn_counts_as", a.warn_counts_as)) if v})
        code, s = cg.http_client(a.api, token)("GET", f"/v1/projects/{urllib.parse.quote(a.project)}/decisions/stats" + (f"?{q}" if q else ""), None)
        if code != 200:
            print(f"서버 조회 실패: HTTP {code} {str(s)[:200]}", file=sys.stderr)
            return 2
        print(json.dumps(s, ensure_ascii=False, indent=1) if a.format == "json" else gs.markdown(s))
        return 0
    files = []
    for p in a.paths:
        pp = pathlib.Path(p)
        files += sorted(pp.rglob("*.json")) if pp.is_dir() else [pp]
    since, until = (us.parse_iso(a.since) if a.since else None), (us.parse_iso(a.until) if a.until else None)
    if (a.since and since is None) or (a.until and until is None):
        print("since/until 은 ISO 날짜(예: 2026-11-01)", file=sys.stderr)
        return 2
    recs, skipped = [], []
    for f in files:
        try:
            recs.append(gs.load_file(f))
        except gs.StatsError as e:
            skipped.append(str(e))
    s = gs.summarize(recs, since, until, warn_counts_as=a.warn_counts_as)
    s["skipped_files"] = len(skipped)
    print(json.dumps(s, ensure_ascii=False, indent=1) if a.format == "json" else gs.markdown(s))
    if skipped:
        print(f"(읽지 못한 파일 {len(skipped)}개: 판정 결과 JSON 이 아님)", file=sys.stderr)
    return 0


def cmd_usage(a):
    """저장된 결과 파일을 읽어 팀·에이전트·모델별 토큰·비용을 합산한다. 파일만 읽는다(DB·네트워크 없음).
    --check 와 --budgets 를 함께 주면 현재 기간의 사용량을 예산 파일과 비교해, 초과·확인 불가면 종료 코드 1."""
    import datetime as dt
    from . import usage as us
    _stdout()
    try:
        group_by = tuple(g for g in a.group.split(",") if g)
        runs, cmps, gates, skipped = us.load(a.paths)
        since = us._parse_ts(a.since) if a.since else None
        until = us._parse_ts(a.until) if a.until else None
        if (a.since and since is None) or (a.until and until is None):
            raise us.UsageError("--since/--until 은 ISO 날짜(예: 2026-11-01 또는 2026-11-01T00:00:00Z)")
        rows = us.aggregate(runs, group_by, since, until)
        sav = us.savings(cmps, gates, a.monthly_calls)
        checks = None
        if a.check:
            if not a.budgets:
                raise us.UsageError("--check 에는 --budgets 파일이 필요하다")
            now = us._parse_ts(a.now) if a.now else dt.datetime.now(dt.timezone.utc)
            if now is None:
                raise us.UsageError("--now 는 ISO 날짜")
            checks = us.check_budgets(runs, us.load_budgets(a.budgets), now)
    except us.UsageError as e:
        print(f"arg usage: {e}", file=sys.stderr)
        return 2
    if not runs and not cmps and not gates:                   # 빈 표를 조용히 내지 않는다
        print(f"arg usage: 집계할 ARG 결과 파일이 없다 (건너뜀 {len(skipped)}개" + (f", 예: {skipped[0][0]} — {skipped[0][1]}" if skipped else "") + ")",
              file=sys.stderr)
    if a.format == "json":
        print(json.dumps({"groups": rows, "savings": sav, "budgets": checks, "skipped": skipped}, ensure_ascii=False, indent=1))
    else:
        print(us.table(rows, group_by))
        if sav:
            print("\n**게이트 통과(pass/warn) 비교의 호출당 차이** (음수 = 줄어듦)")
            for s in sav:
                tail = ""
                if "monthly_tokens_delta" in s:
                    tail = f" | 월 {s['assumed_monthly_calls']:,}회 가정 시 토큰 {s['monthly_tokens_delta']:+,.0f}" if s["monthly_tokens_delta"] is not None else ""
                    tail += f", 비용 ${s['monthly_cost_delta']:+.4f}(가정)" if s.get("monthly_cost_delta") is not None else ", 비용 모름"
                td, cdv = s["tokens_per_call_delta"], s["cost_per_call_delta"]
                print(f"- {s['team']}/{s['agent']} {s['base']}→{s['head']} ({s['decision']}): 토큰 "
                      + (f"{td:+,.0f}/호출" if td is not None else "미측정") + ", 비용 "
                      + (f"{cdv:+.2e}$/호출" if cdv is not None else "모름") + tail)
        if checks is not None:
            print("\n**예산 검사**")
            for c in checks:
                print(f"- [{c['status'].upper()}] {c['name']} ({c['period']}, 실행 {c['runs']}건): 토큰 {c['tokens']:,}, 아는 비용 ${c['cost_usd_known_part']:.6f}"
                      + (" — " + "; ".join(c["reasons"]) if c["reasons"] else ""))
        for f, why in skipped:
            print(f"건너뜀: {f} ({why})", file=sys.stderr)
    if checks is not None and any(c["status"] != "ok" for c in checks):
        return 1
    return 0


def main(argv=None):
    _stdout()
    ap = argparse.ArgumentParser(prog="arg", description="ARG: 모델·프롬프트 변경 전후(base/head) 비교 (v0.1 report-only)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ds = sub.add_parser("datasets", help="평가 데이터셋 도구").add_subparsers(dest="ds_cmd", required=True)
    sg = ds.add_parser("suggest", help="사람 감사용 라벨 자동 제안(결정적 규칙 T1, 모델 호출 없음). 제안일 뿐 정답이 아니다")
    sg.add_argument("--cases", required=True, help="케이스 jsonl(id + evidence 또는 log)")
    sg.add_argument("--ids", help="감사 대상 id 목록 CSV(id 열). 없으면 전체")
    sg.add_argument("--out", required=True, help="출력(.csv 또는 .json)")
    sg.set_defaults(fn=cmd_datasets_suggest)
    st = sub.add_parser("setup", help="사용할 제공사·판정 모델을 고르고 키 설정을 안내한다(기본은 계획만 출력, 파일은 --write 를 줄 때만 쓴다)")
    st.add_argument("--providers", help="쓸 제공사(쉼표): upstage,openai,anthropic,google")
    st.add_argument("--main", help="메인 판정 모델(없으면 추천)"); st.add_argument("--cross", help="교차 판정 모델(없으면 추천, none 이면 끔)")
    st.add_argument("--gateway-url", help="모델 게이트웨이 주소(기본 ARG_GATEWAY_URL 또는 http://127.0.0.1:4000)")
    st.add_argument("--env-file", help="ARG .env 경로(기본: 저장소 루트 .env)")
    st.add_argument("--print", dest="print_plan", action="store_true", help="계획만 출력(기본 동작, 아무 파일도 쓰지 않는다)")
    st.add_argument("--write", action="store_true", help="ARG .env 에 ARG_* 값만 기록한다(기존 파일은 .env.bak 로 백업, 다른 줄은 보존)")
    st.add_argument("--print-gateway-config", action="store_true", help="선택한 모델의 LiteLLM model_list 설정 조각을 출력한다(키 값 없음)")
    st.add_argument("--check", action="store_true", help="게이트웨이 도달·모델 목록만 점검한다(모델 호출·토큰 소비 없음)")
    st.add_argument("--interactive", action="store_true", help="질문하며 정한다(터미널에서만)")
    st.add_argument("--write-keys", action="store_true", help="현재 환경변수의 제공사 키를 --gateway-env 파일에 쓴다(홈 안 경로만, 권한 0600, 값은 출력하지 않는다)")
    st.add_argument("--gateway-env", help="--write-keys 로 쓸 게이트웨이용 env 파일 경로")
    st.set_defaults(fn=cmd_setup)
    from . import prompt_cmd as _pc
    _pc.add_parser(sub)
    from .tree import cmd as _tree_cmd
    _tree_cmd.add_parser(sub)
    from .sdk import cmd as _sdk_cmd
    _sdk_cmd.add_parser(sub)
    from . import refs_cmd as _refs_cmd
    _refs_cmd.add_parser(sub)
    jg = sub.add_parser("judges", help="판정 모델 구성(메인 + 고위험 교차)과 우리가 한 검증 요약, 경고를 보여 준다")
    jg.add_argument("--main"); jg.add_argument("--cross"); jg.add_argument("--cross-labels")
    jg.set_defaults(fn=cmd_judges)
    r = sub.add_parser("run", help="에이전트 실행 + 채점 + 공통 JSON")
    r.add_argument("--preflight", choices=["on", "off"], default="on", help="실행 전 모델 사전 검증(키·목록·시험 호출 1회). 환경변수 ARG_PREFLIGHT=off 로도 끈다")
    r.add_argument("--ref", required=True); r.add_argument("--run-id")
    r.add_argument("--model"); r.add_argument("--prompt")
    r.add_argument("--entry", metavar="모듈:함수", help="내 Python 함수로 답한다(`def f(log: str) -> str`). 함수 안에서 arg.sdk.complete 를 쓰면 토큰·비용이 합산된다. 이때 --model·--prompt 는 생략할 수 있다")
    r.add_argument("--cases"); r.add_argument("--prompts-dir")
    r.add_argument("--prompt-ref", metavar="name@vN", help="결과에 기록할 프롬프트 이름·버전(기본: --prompt 값). 프롬프트 저장소의 버전을 임시 파일로 내려받아 실행하는 Job 이 쓴다. 버전은 이름 뒤 `@v정수` 로 적는다")
    r.add_argument("--prompt-source", choices=["registry", "file", "builtin"], help="프롬프트 출처 기록(기본: 내장 템플릿이면 builtin, 아니면 file)")
    r.add_argument("--prompt-override", metavar="파일", help="내장 분류 템플릿(--prompt classify-p1)의 구획을 덮어쓰는 파일(바꿀 구획만 적어도 된다). 권장본과 다르면 정확도·형식 성공률이 보장되지 않는다(docs/prompts.md)")
    r.add_argument("--judge-prompt", metavar="파일", help="판정 프롬프트(criteria·재검토 질문)의 구획을 덮어쓰는 파일. 권장본과 다르면 이전 결과와 비교할 수 없다(docs/prompts.md)")
    r.add_argument("--prompt-var", action="append", default=[], metavar="이름=값", help="덮어쓴 구획 안의 {{이름}} 변수 값(반복 가능)")
    from . import judges as _jd
    r.add_argument("--judge", default=ac.cfg("ARG_JUDGE") or _jd.DEFAULT_MAIN, help="메인 판정 모델(기본 %(default)s, none 이면 판정 없이 규칙 지표만)")
    r.add_argument("--cross-judge", default=ac.cfg("ARG_CROSS_JUDGE") or _jd.DEFAULT_CROSS,
                   help="교차 판정 모델(기본 %(default)s, none 이면 끔). 고위험 라벨 케이스만 한 번 더 채점하고 메인과 갈리면 사람 검토로 보낸다")
    r.add_argument("--review-config", help="사람 검토로 보낼 기준 YAML(high_risk_labels, ambiguous_low, ambiguous_high, on_cross_disagree). 없으면 기본값(arg/router.py)")
    r.add_argument("--cross-labels", default=",".join(_jd.DEFAULT_CROSS_LABELS), help="교차 판정할 고위험 라벨(쉼표 구분, 기본 %(default)s)")
    r.add_argument("--cross-recheck", action=argparse.BooleanOptionalAction, default=False,
                   help="메인·교차 판정이 갈리면 서로의 판정·이유를 보여 주고 1회 재검토한 뒤, 그래도 갈릴 때만 사람 검토로 보낸다(기본 꺼짐: 갈리자마자 사람 검토. 같은 제공사 구성에서는 재검토가 오판 포착률을 떨어뜨려 켜지 않기를 권한다, docs/judges.md)")
    r.add_argument("--t1-rules", default=None,
                   help="결정적 1차 규칙(모델 호출 생략, 쉼표 구분). 현재 unspecified: 래퍼 줄(종료 코드 등)만 있고 원인 줄이 없으면 unspecified_failure 로 확정. "
                        "기본은 꺼짐 — 정답이 있는 평가에서 켜면 모델이 아니라 규칙의 점수가 섞인다(docs/labels.md)")
    r.add_argument("--repeats", type=int, default=3); r.add_argument("--workers", type=int, default=4)
    r.add_argument("--limit", type=int, default=0); r.add_argument("--max-tokens", type=int, default=120)
    r.add_argument("--max-input-chars", type=int, default=ac.DEFAULT_MAX_INPUT_CHARS, help="케이스 입력(로그)의 글자 수 상한(#201). 넘으면 앞 20%%와 뒤를 남기고 중간을 생략하며 결과에 표시한다. 0 이면 끔")
    r.add_argument("--temperature", type=float, default=0.0); r.add_argument("--out")
    r.add_argument("--no-trace", "--no-langfuse", dest="no_trace", action="store_true", help="trace(관측) 확인·큐 적재 건너뜀(--no-langfuse 는 하위호환 별칭)")
    r.add_argument("--queue", action="store_true", help="사람 검토 대상을 trace 큐(human-review)에 추가")
    r.add_argument("--flush-wait", type=int, default=15, help="trace 수집 대기(초)")
    r.add_argument("--team", help="집계용 팀 태그(소문자 영숫자·_-, 결과 파일에만 저장)")
    r.add_argument("--agent", help="집계용 에이전트 태그")
    r.add_argument("--max-cost-usd", type=float, help="이 실행의 에이전트 호출 비용 상한(USD). 가격 미등록 모델이면 거부. 병렬 호출로 조금 넘길 수 있음")
    r.add_argument("--max-total-tokens", type=int, help="이 실행의 에이전트 호출 토큰 상한(입력+출력)")
    r.set_defaults(fn=cmd_run)

    c = sub.add_parser("convert"); c.add_argument("--raw", required=True); c.add_argument("--out", required=True)
    c.add_argument("--ref"); c.add_argument("--run-id"); c.set_defaults(fn=cmd_convert)

    rs_ = sub.add_parser("rescore", help="저장된 응답을 새 정답(accept 포함)으로 모델 호출 없이 재채점")
    rs_.add_argument("--raw", required=True); rs_.add_argument("--cases", required=True); rs_.add_argument("--out", required=True)
    rs_.set_defaults(fn=cmd_rescore)
    sp_ = sub.add_parser("split", help="케이스 파일을 공개/비공개로 결정적 분리(sha256(seed+id))")
    sp_.add_argument("--cases", required=True); sp_.add_argument("--out-dir", required=True)
    sp_.add_argument("--hidden-frac", type=float, default=0.3); sp_.add_argument("--seed", type=int, default=0)
    sp_.set_defaults(fn=cmd_split)

    k = sub.add_parser("compare", allow_abbrev=False)   # --out 이 --out-dir 로 줄임 해석되면 파일 이름의 폴더가 생긴다
    k.add_argument("base"); k.add_argument("head")
    k.add_argument("--out-dir"); k.add_argument("--name"); k.set_defaults(fn=cmd_compare)

    p = sub.add_parser("report"); p.add_argument("cmp"); p.add_argument("--format", choices=["github", "summary"], default="github")
    p.add_argument("--gate", help="arg gate --out 결정 JSON. 주면 한 줄 요약에 판정을 넣는다")
    p.add_argument("--out"); p.add_argument("--links", action="store_true", help="trace 링크 포함(로컬 trace 주소는 CI 에서 열 수 없어 기본은 제외)")
    p.set_defaults(fn=cmd_report)

    v = sub.add_parser("review"); v.add_argument("action", choices=["list", "apply", "confirm", "report"])
    v.add_argument("--run", required=True); v.add_argument("--decisions"); v.add_argument("--reviewer", default="claude-provisional")
    v.add_argument("--project", help="confirm 을 이 프로젝트(slug)의 DB 감사 기록에도 남긴다(env ARG_DATABASE_URL 필요)")
    v.set_defaults(fn=cmd_review)

    g = sub.add_parser("gate"); g.add_argument("cmp"); g.add_argument("--policy", help="정책 파일(팀 정책이면 inherit 를 따라 해석)")
    g.add_argument("--attachments", help="정책 연결 파일(attachments.yaml). --repo/--branch/--paths 로 정책을 고른다")
    g.add_argument("--repo"); g.add_argument("--branch"); g.add_argument("--paths", nargs="*"); g.add_argument("--tags", nargs="*")
    g.add_argument("--checks-dir", help="평가 템플릿 폴더(기본: 정책 폴더 옆 checks/)")
    g.add_argument("--out"); g.add_argument("--allow-not-ready", action="store_true")
    g.set_defaults(fn=cmd_gate)

    pp = sub.add_parser("policy", help="정책 임계값 점검·보정 제안·승인 기록(모델 호출 없음). 보정은 제안만, 승인은 사람이 명시적으로")
    pp_sub = pp.add_subparsers(dest="policy_cmd", required=True)
    ppc = pp_sub.add_parser("check", help="정책 파일 검증(직접 수정한 뒤 확인)"); ppc.add_argument("policy"); ppc.set_defaults(fn=cmd_policy)
    ppr = pp_sub.add_parser("resolve", help="팀 정책의 상속(inherit)·규칙 추가/제거/덮어쓰기·평가 템플릿을 펼친 최종 정책과 지문을 보인다")
    ppr.add_argument("policy"); ppr.add_argument("--checks-dir"); ppr.add_argument("--out", help="펼친 정책 YAML 경로(검토·감사용)")
    ppr.set_defaults(fn=cmd_policy_resolve)
    ppk = pp_sub.add_parser("calibrate", help="내 비교 결과(케이스별 정오 포함)로 small_drop 임계값 후보를 제안(보정용/검증용 분할)")
    ppk.add_argument("cmp", nargs="+", help="arg compare 가 만든 비교 JSON(퇴행 있는 변경과 없는 변경을 함께)")
    ppk.add_argument("--policy", required=True); ppk.add_argument("--truth", help="실제 퇴행 여부 JSON {비교 이름(head run_id): true/false}. 없으면 기본 정의")
    ppk.add_argument("--groups", help="케이스 묶음 JSON {case_id: 묶음(예: 저장소)}. 묶음 단위로 보정용/검증용을 나눈다")
    ppk.add_argument("--material-pp", type=float, default=3.0, help="기본 정의의 실질 하락폭(%%p)")
    ppk.add_argument("--write", help="제안 값을 담은 사본 YAML 경로(입력과 달라야 함, 승인 전 상태)"); ppk.add_argument("--json-out")
    ppk.set_defaults(fn=cmd_policy)
    ppa = pp_sub.add_parser("approve", help="사람이 임계값·데이터셋을 승인했음을 정책 파일의 approval 에 기록(--yes 가 있어야 씀)")
    ppa.add_argument("policy"); ppa.add_argument("--by", required=True, help="승인하는 사람"); ppa.add_argument("--evidence", required=True, help="검토 근거(보고서·PR 링크)")
    ppa.add_argument("--thresholds", action="store_true", help="임계값을 승인"); ppa.add_argument("--dataset-digest", help="승인할 데이터셋 지문")
    ppa.add_argument("--cases", help="케이스 파일(JSONL)에서 데이터셋 지문을 바로 계산해 승인 대상으로 사용(모델 실행 불필요)"); ppa.add_argument("--from-cmp", help="이 비교 JSON 의 head 데이터셋 지문을 승인 대상으로 사용"); ppa.add_argument("--yes", action="store_true")
    ppa.set_defaults(fn=cmd_policy)

    atr = sub.add_parser("adapt-trace", help="에이전트 실행 기록(LangChain 메시지·OpenAI chat·OpenAI Responses 모양)에서 tool_calls 를 뽑는다(모델 호출 없음)")
    atr.add_argument("trace", help="실행 기록 JSON 파일"); atr.add_argument("--format", required=True, choices=["langchain-messages", "openai-chat", "openai-responses"])
    atr.add_argument("--keep-args", action="store_true", help="도구 인자도 남긴다(기본은 이름만)"); atr.add_argument("--out"); atr.set_defaults(fn=cmd_adapt_trace)
    grd = sub.add_parser("groundedness", help="답이 근거 안에 있는지 판정 모델로 채점해 결과 문서에 groundedness_judge 지표를 더한다(RAG 근거 충실도, 호출 비용 발생)")
    grd.add_argument("result", help="arg 결과 JSON"); grd.add_argument("--contexts", required=True, help="JSONL: {case_id, context}")
    grd.add_argument("--judge", required=True, help="판정 모델 이름"); grd.add_argument("--out", required=True); grd.add_argument("--max-cases", type=int)
    grd.add_argument("--yes", action="store_true", help="판정 모델 호출을 승인한다(없으면 건수·토큰만 보여 주고 끝)"); grd.set_defaults(fn=cmd_groundedness)
    pwp = sub.add_parser("pairwise", help="정답 라벨 없이 변경 전·후 출력을 판정 모델이 순서를 바꿔 비교해 head 결과 문서에 pairwise_judge 지표를 더한다(호출 비용 발생)")
    pwp.add_argument("base", help="변경 전 결과 JSON"); pwp.add_argument("head", help="변경 후 결과 JSON"); pwp.add_argument("--inputs", required=True, help="JSONL: {case_id, input}")
    pwp.add_argument("--judge", required=True, help="판정 모델 이름"); pwp.add_argument("--out", required=True); pwp.add_argument("--max-cases", type=int)
    pwp.add_argument("--yes", action="store_true", help="판정 모델 호출을 승인한다(없으면 건수·토큰만 보여 주고 끝)"); pwp.set_defaults(fn=cmd_pairwise)
    rbp = sub.add_parser("rubric", help="정답 라벨 없이, 출력이 팀이 정한 규칙(기준 파일)을 지키는지 판정 모델이 예/아니오로 판정해 결과 문서에 rubric_judge 지표를 더한다(호출 비용 발생)")
    rbp.add_argument("result", help="arg 결과 JSON"); rbp.add_argument("--rubric", required=True, help="팀이 정한 기준 파일(YAML)")
    rbp.add_argument("--inputs", help="JSONL: {case_id, input} (있으면 판정 모델이 입력도 본다)")
    rbp.add_argument("--judge", required=True, help="판정 모델 이름"); rbp.add_argument("--out", required=True); rbp.add_argument("--max-cases", type=int)
    rbp.add_argument("--yes", action="store_true", help="판정 모델 호출을 승인한다(없으면 건수·토큰만 보여 주고 끝)"); rbp.set_defaults(fn=cmd_rubric)
    cig = sub.add_parser("ci-gate", help="PR 의 base·head 결과를 ARG 서버에 올려 서버에서 비교·결정(#193). 토큰은 env ARG_API_TOKEN")
    cig.add_argument("--api", required=True, help="ARG API 주소(https)"); cig.add_argument("--project", required=True)
    cig.add_argument("--dataset-id", required=True); cig.add_argument("--policy-id", required=True)
    cig.add_argument("--base", required=True); cig.add_argument("--head", required=True)
    cig.add_argument("--base-sha"); cig.add_argument("--head-sha"); cig.add_argument("--out"); cig.add_argument("--md")
    cig.add_argument("--allow-not-ready", action="store_true", help="0단계(보고만): 승인 전이라 not_ready 인 결정을 종료 코드 0 으로 둔다. fail(하락·상한 위반)은 풀리지 않는다")
    cig.set_defaults(fn=cmd_ci_gate)
    rjd = sub.add_parser("rejudge", help="저장된 출력(raw)을 다른 판정 모델로 다시 채점(#187, 판정 호출 비용 발생)")
    rjd.add_argument("--raw", required=True); rjd.add_argument("--cases", required=True); rjd.add_argument("--judge", required=True)
    rjd.add_argument("--out", required=True)
    rjd.set_defaults(fn=cmd_rejudge)
    jag = sub.add_parser("judge-agreement", help="두 판정 결과(raw 또는 rejudge 출력)의 일치도·Cohen kappa(#187)")
    jag.add_argument("left"); jag.add_argument("right")
    jag.set_defaults(fn=cmd_judge_agreement)
    gst = sub.add_parser("gate-stats", help="판정 결과 파일들의 판정 비율·not_ready·fail·not_run 사유별 건수(#169, 읽기 전용)")
    gst.add_argument("paths", nargs="*", help="arg gate --out / arg pr-check --out JSON 파일 또는 폴더(--api 를 주면 생략)")
    gst.add_argument("--api", help="ARG 서버 주소: 서버의 결정 기록으로 집계(오탐·미탐 표시 포함, #183)"); gst.add_argument("--project")
    gst.add_argument("--since"); gst.add_argument("--until", help="ISO 날짜(파일 수정 시각 기준). until 은 포함하지 않음")
    gst.add_argument("--format", choices=["md", "json"], default="md")
    gst.add_argument("--warn-counts-as", choices=["both", "blocked", "passed", "by_approval"], default="both",
                     help="warn 결정을 오탐·미탐 분모 어디에 넣을지(팀이 정함, #338). both=양쪽(기본, 예전 동작), by_approval=승인 대기였던 warn 만 막은 것으로")
    gst.set_defaults(fn=cmd_gate_stats)
    us_ = sub.add_parser("usage", help="저장된 결과 파일의 토큰·비용 합산(읽기 전용, #130)")
    us_.add_argument("paths", nargs="+", help="결과·비교·결정 JSON 파일 또는 폴더")
    us_.add_argument("--group", default="team,agent", help="묶는 기준(쉼표): team,agent,model")
    us_.add_argument("--since"); us_.add_argument("--until", help="ISO 날짜. until 은 포함하지 않음")
    us_.add_argument("--monthly-calls", type=int, help="월 호출 수 가정(있을 때만 월간 차이 계산, 가정으로 표시)")
    us_.add_argument("--budgets", help="예산 파일(YAML, version 1)"); us_.add_argument("--check", action="store_true", help="예산 검사(초과·확인 불가면 exit 1)")
    us_.add_argument("--now", help="기간 기준 시각(ISO, 기본 지금 UTC)"); us_.add_argument("--format", choices=["table", "json"], default="table")
    us_.set_defaults(fn=cmd_usage)

    ps = sub.add_parser("push-scores"); ps.add_argument("--run", required=True); ps.add_argument("--metrics", help="쉼표 구분(기본: correctness,evidence,safety,human_correct)")
    ps.set_defaults(fn=cmd_push_scores)

    u = sub.add_parser("publish"); u.add_argument("cmp"); u.add_argument("--to", required=True); u.add_argument("--title")
    u.set_defaults(fn=cmd_publish)

    db = sub.add_parser("db", help="DB 연결·마이그레이션 관리(#111). 연결은 env ARG_DATABASE_URL 로만(런타임 핫스왑 없음)")
    db_sub = db.add_subparsers(dest="db_cmd", required=True)
    dbc = db_sub.add_parser("current", help="현재 alembic 리비전 + EXPECTED_TABLES 대비 테이블 drift")
    dbc.set_defaults(fn=cmd_db_current)
    dbu = db_sub.add_parser("upgrade", help="alembic upgrade 실행(기본 head)")
    dbu.add_argument("--to", default="head", help="올릴 대상 리비전(기본: head)")
    dbu.set_defaults(fn=cmd_db_upgrade)
    dbk = db_sub.add_parser("check", help="연결 가능 + 스키마 head 검사(exit 0/1/2, CI·헬스체크용)")
    dbk.set_defaults(fn=cmd_db_check)

    usr = sub.add_parser("user", help="사용자 관리")
    usr_sub = usr.add_subparsers(dest="user_cmd", required=True)
    ca = usr_sub.add_parser("create-admin", help="플랫폼 관리자 계정 생성(#83). 식별자는 이메일 형식이 아니어도 된다")
    ca.add_argument("--email", required=True, help="로그인 식별자. 이메일 형식이 아니어도 된다")
    ca.add_argument("--subject", help="생략 시 식별자를 subject 로 사용")
    ca.add_argument("--random", action="store_true", help="무작위 비밀번호를 생성해 1회 출력(getpass 대신)")
    ca.add_argument("--password-env", help="이 환경변수에서 비밀번호를 읽는다(argv 노출 금지용, bootstrap Job 에서 사용)")
    ca.add_argument("--if-not-exists", action="store_true", help="이미 있으면 비번을 바꾸지 않고 건너뛴다(멱등, 부트스트랩용)")
    ca.add_argument("--require-password-change", action="store_true",
                    help="첫 로그인 뒤 비밀번호를 바꿔야 다른 기능을 쓸 수 있게 한다(#313). --random 이면 자동으로 켜진다")
    ca.add_argument("--only-if-no-admin", action="store_true",
                    help="플랫폼 관리자가 이미 있으면 새 식별자 생성을 거부한다(exit 1). 같은 식별자 재실행은 --if-not-exists 와 함께 멱등")
    ca.set_defaults(fn=cmd_user_create_admin)

    sc = sub.add_parser("scan", help="취약점 스캐너(Trivy)를 명시한 경로로 실행해 보고서를 만든다(#150, 선택 도구)")
    sc.add_argument("--trivy", required=True, help="Trivy 실행 파일 경로(ARG 에 포함되지 않은 외부 도구)"); sc.add_argument("--target", required=True, help="폴더(fs) 또는 이미지 이름(image)")
    sc.add_argument("--kind", choices=["fs", "image"], default="fs"); sc.add_argument("--out", required=True)
    sc.add_argument("--cache-dir", help="취약점 DB 캐시 폴더(DB 시점을 보고서에 기록한다)"); sc.add_argument("--skip-db-update", action="store_true", help="DB 를 갱신하지 않는다(전후 비교는 같은 DB 로 해야 한다)")
    sc.add_argument("--file-pattern", action="append", help="스캐너가 못 알아보는 파일 이름 지정. 예: pip:requirements.*\\.lock (기본: pip:requirements.*\\.lock)")
    sc.add_argument("--verify-asset", help="스캐너 릴리스 아카이브(예: trivy_0.76.1_macOS-ARM64.tar.gz). 주면 서명을 검증한 뒤에만 스캔한다(#181)")
    sc.add_argument("--verify-bundle", help="그 아카이브의 sigstore 번들(<아카이브>.sigstore.json)")
    sc.add_argument("--trivy-version", help="릴리스 태그(예: v0.76.1). 서명 주체를 이 태그의 릴리스 워크플로로 고정한다")
    sc.add_argument("--cosign", default="cosign", help="cosign 실행 파일 경로(외부 도구)")
    sc.set_defaults(fn=cmd_scan)
    sx = sub.add_parser("scan-compare", help="두 취약점 보고서(base, head)를 비교해 PR 이 만든 변화로 판정(#150)")
    sx.add_argument("base"); sx.add_argument("head")
    sx.add_argument("--fail-on", default="CRITICAL", help="이 심각도 이상의 새 취약점이 있으면 FAIL"); sx.add_argument("--warn-on", default="HIGH")
    sx.add_argument("--only-fixed", action="store_true", help="수정 버전이 있는 취약점만 센다")
    sx.add_argument("--expect", help="스캐너가 봐야 하는 생태계(쉼표 구분, 예: pip,npm). 빠지면 not_ready")
    sx.add_argument("--allow-db-drift", action="store_true", help="DB 시점이 다르거나 모르는 것을 not_ready 로 보지 않는다(주의로만 표시)")
    sx.add_argument("--require-verified-scanner", action="store_true", help="양쪽 보고서의 스캐너 배포본 서명이 검증되지 않았으면 not_ready(#181)")
    sx.add_argument("--out"); sx.add_argument("--md"); sx.set_defaults(fn=cmd_scan_compare)
    zd_ = sub.add_parser("zap-diff", help="OWASP ZAP 보고서(traditional-json) 두 개를 비교해 PR 이 만든 변화로 판정(프로토타입, ZAP 은 외부 도구)")
    zd_.add_argument("base"); zd_.add_argument("head")
    zd_.add_argument("--fail-on", default="HIGH", choices=["high", "medium", "low", "info", "HIGH", "MEDIUM", "LOW", "INFO"], help="이 위험도 이상의 새 지적이 있으면 FAIL(기본 HIGH)")
    zd_.add_argument("--warn-on", default="MEDIUM", choices=["high", "medium", "low", "info", "HIGH", "MEDIUM", "LOW", "INFO"], help="이 위험도 이상이면 WARN(기본 MEDIUM)")
    zd_.add_argument("--min-confidence", default="LOW", choices=["low", "medium", "high", "confirmed", "LOW", "MEDIUM", "HIGH", "CONFIRMED"], help="이 신뢰도 미만의 지적은 세지 않는다(기본 LOW)")
    zd_.add_argument("--ignore", action="append", help="무시할 ZAP 지적 id(alertRef 또는 pluginid, 반복 가능). 사유가 남도록 --ignore-file 을 권장")
    zd_.add_argument("--ignore-file", help='무시 목록 JSON {"ignore":[{"id","reason","expires"?}]} — 사유 필수, 만료되면 다시 센다')
    zd_.add_argument("--allow-drift", action="store_true", help="ZAP 버전·대상·점검 범위 불일치를 not_ready 로 보지 않는다(주의로만 표시)")
    zd_.add_argument("--out"); zd_.add_argument("--md"); zd_.set_defaults(fn=cmd_zap_diff)
    sf_ = sub.add_parser("sarif-compare", help="SARIF 2.1.0 보고서(CodeQL·Semgrep 등) 두 개를 비교해 PR 이 만든 변화로 판정(#171, 스캐너는 외부 도구)")
    sf_.add_argument("base"); sf_.add_argument("head")
    sf_.add_argument("--fail-on", default="error", choices=["error", "warning", "note", "ERROR", "WARNING", "NOTE"], help="이 수준 이상의 새 지적이 있으면 FAIL(기본 error)")
    sf_.add_argument("--warn-on", default="warning", choices=["error", "warning", "note", "ERROR", "WARNING", "NOTE"], help="이 수준 이상이면 WARN(기본 warning)")
    sf_.add_argument("--allow-drift", action="store_true", help="도구 이름·버전 불일치를 not_ready 로 보지 않는다(실행 실패·결과 없음은 계속 차단)")
    sf_.add_argument("--out"); sf_.add_argument("--md"); sf_.set_defaults(fn=cmd_sarif_compare)
    wcp = sub.add_parser("web-check", help="배포된 URL 의 응답 헤더 점검(#154, 모델 호출 없음)")
    wcp.add_argument("url"); wcp.add_argument("--allow-private", action="store_true", help="사설·루프백 주소 허용(로컬 시험용, 기본은 막음)")
    wcp.add_argument("--no-probe", action="store_true", help="이상 입력 요청(스택 트레이스 점검)을 보내지 않는다(요청 1회만)")
    wcp.add_argument("--session-file", help="인증 세션 파일(줄마다 `Header: 값` 또는 `a=b; c=d` 쿠키). 값은 출력·기록하지 않고 처음 요청한 출처에만 보낸다. 환경변수 ARG_PROBE_COOKIE·ARG_PROBE_HEADER 도 가능")
    wcp.add_argument("--timeout", type=float, default=10.0); wcp.add_argument("--out"); wcp.add_argument("--md"); wcp.set_defaults(fn=cmd_web_check)
    wpp = sub.add_parser("web-probe", help="허가받은 대상에만 하는 능동 점검(A01·A05·A07, 모델 호출 없음). 허용 목록 또는 --i-own-this-target 필요")
    wpp.add_argument("url")
    wpp.add_argument("--allowlist", help='허용 목록 JSON: {"targets":[{"host","port"?,"owner","confirmation","expires"?}]} (docs/web-probe.md)')
    wpp.add_argument("--i-own-this-target", action="store_true", help="이 대상은 내가 소유하거나 허가받았다(사설·루프백 주소에만 통한다)")
    wpp.add_argument("--allow-public", action="store_true", help="공개 주소 허용(허용 목록 항목도 있어야 한다. 기본은 거부)")
    wpp.add_argument("--protected-path", action="append", help="인증 없이 접근되면 안 되는 경로(A01, 반복 가능)")
    wpp.add_argument("--reflect-path"); wpp.add_argument("--reflect-param", help="입력이 반사되는지 볼 경로와 쿼리 파라미터 이름(A05)")
    wpp.add_argument("--login-path", help="로그인 POST 경로(A07: 존재하지 않는 계정에 틀린 비밀번호만 보낸다)")
    wpp.add_argument("--user-field", default="username"); wpp.add_argument("--pass-field", default="password")
    wpp.add_argument("--attempts", type=int, default=6, help="로그인 시도 횟수(1~10, 기본 6)")
    wpp.add_argument("--max-requests", type=int, default=None, help="총 요청 상한(1~100). 생략하면 계획한 요청 수(최소 20)로 자동 설정")
    wpp.add_argument("--session-file", help="인증 세션 파일(줄마다 `Header: 값` 또는 `a=b; c=d` 쿠키, .gitignore 되는 로컬 파일). 값은 출력·기록하지 않고 접속 대상에만 보낸다. 환경변수 ARG_PROBE_COOKIE·ARG_PROBE_HEADER 도 가능")
    wpp.add_argument("--crawl-depth", type=int, default=0, help="허가 대상 안 같은 출처 링크 크롤링 깊이(0=안 함, 최대 3). 시작 `/` + robots.txt·sitemap.xml")
    wpp.add_argument("--crawl-pages", type=int, default=10, help="크롤링 페이지 수 상한(1~40, 기본 10)")
    wpp.add_argument("--known-paths", help="알려진 노출 경로 프로필(쉼표 구분): common, wordpress, juice-shop. 본문 서명이 맞을 때만 지적")
    wpp.add_argument("--login-method", default="POST", choices=["POST", "GET"]); wpp.add_argument("--login-format", default="form", choices=["form", "json"])
    wpp.add_argument("--login-field", action="append", help="로그인 요청에 더 넣을 필드 이름=값(반복 가능, 예: Login=Login)")
    wpp.add_argument("--login-csrf", help="로그인 페이지의 CSRF 토큰 필드 이름(`auto` 이면 이름에 csrf/token 이 들어간 hidden 입력). 시도마다 페이지를 먼저 받는다")
    wpp.add_argument("--login-page", help="CSRF 토큰을 받을 페이지 경로(기본: 로그인 경로)")
    wpp.add_argument("--redirect-path"); wpp.add_argument("--redirect-param", help="열린 리디렉션 점검: 이 경로·파라미터에 외부 주소를 넣어 Location 이 그대로 나오는지(따라가지 않음)")
    wpp.add_argument("--strict-rate-limit", action="store_true", help="이 앱은 로그인 잠금을 응답(429·잠금 문구)으로 알린다고 보증한다. 켜면 신호가 없고 응답이 시도마다 같을 때 warn 으로 확정 지적한다(기본은 info: 조용한 잠금 앱 오탐 방지)")
    wpp.add_argument("--session-id-path"); wpp.add_argument("--session-id-cookie", help="세션 ID 예측성 점검: 이 경로를 3번 요청해 이 쿠키의 숫자가 일정 간격으로 늘어나는지")
    wpp.add_argument("--session-id-method", default="POST", choices=["POST", "GET"])
    wpp.add_argument("--interval", type=float, default=0.5, help="요청 간격(초, 기본 0.5)")
    wpp.add_argument("--timeout", type=float, default=10.0); wpp.add_argument("--out"); wpp.add_argument("--md"); wpp.set_defaults(fn=cmd_web_probe)
    wl = sub.add_parser("web-lab", help="정답을 아는 취약 연습 앱을 127.0.0.1 에 띄우고 정답표 출력(점검 도구 검증용)")
    wl.add_argument("--seed", type=int, default=1); wl.add_argument("--variant", default="mixed", choices=["vulnerable", "secure", "mixed"])
    wl.add_argument("--plant", action="append", help="심을 취약점 id(반복 가능, 주면 variant 무시)"); wl.add_argument("--port", type=int, default=0); wl.set_defaults(fn=cmd_web_lab)
    mt = sub.add_parser("matrix", help="같은 데이터셋의 실행 결과 여러 개를 한 표로 비교(모델·프롬프트 교체 후보, #144)")
    mt.add_argument("results", nargs="+", help="arg run 이 만든 결과 JSON 2개 이상"); mt.add_argument("--baseline", type=int, default=0, help="기준 실행의 번호(0부터, 기본 첫 번째)")
    mt.add_argument("--out", help="결과 JSON 경로"); mt.add_argument("--md", help="마크다운 파일 경로"); mt.set_defaults(fn=cmd_matrix)
    pc = sub.add_parser("pr-check", help="PR diff 를 체크리스트(코드 품질·보안·AI 품질)로 점검(#138). 규칙은 LLM 없이, LLM 항목은 --llm 을 줘야 실행")
    pc.add_argument("--diff", help="통합 diff 파일 경로('-' 는 표준입력)"); pc.add_argument("--base", help="git ref (base...head 의 base)")
    pc.add_argument("--scan-result", help="취약점 스캔 비교 결과 JSON(arg scan-compare --out). 의존성·Dockerfile 변경 PR 의 근거로 쓴다(#150)")
    pc.add_argument("--root", default=".", help="저장소 위치. 이미지·웹 설정처럼 파일 전체를 읽는 규칙이 이 폴더 안에서만 읽는다(기본: 현재 폴더)")
    pc.add_argument("--head", default="HEAD"); pc.add_argument("--checklist", help="사용자 체크리스트 YAML(기본에 얹는다)")
    pc.add_argument("--arg-result", help="회귀 비교 판정 JSON(arg gate --out). 프롬프트·모델 설정 변경 PR 의 근거로 쓴다")
    pc.add_argument("--llm", help="LLM 항목을 이 모델로 판정(실제 호출·비용 발생)"); pc.add_argument("--max-diff-chars", type=int, default=12000)
    pc.add_argument("--out", help="결과 JSON 경로"); pc.add_argument("--md", help="PR 코멘트용 마크다운 경로")
    pc.add_argument("--mode", choices=["enforce", "observe"], default="enforce",
                    help="#349: observe 면 체크리스트 결과를 기록만 하고 종료 코드 0(회귀 게이트의 관찰 모드와 따로 정한다). 입력 오류(2)는 그대로")
    pc.set_defaults(fn=cmd_pr_check)
    ck_ = sub.add_parser("checks", help="평가 템플릿(checks) 도구(#331~#333)")
    ck_sub = ck_.add_subparsers(dest="checks_cmd", required=True)
    cka = ck_sub.add_parser("apply", help="저장된 결과 파일에 평가 템플릿을 적용해 선언 지표를 붙인다(모델 호출 없음)")
    cka.add_argument("run"); cka.add_argument("--check", nargs="+", required=True, help="평가 템플릿 YAML(여러 개)"); cka.add_argument("--out")
    cka.set_defaults(fn=cmd_checks)
    scn = sub.add_parser("scenario", help="시나리오(뉴스·CI 데이터 기반) 오프라인 재현과 기대 판정 대조(#339·#340, 모델 호출 없음)")
    scn_sub = scn.add_subparsers(dest="scenario_cmd", required=True)
    scr = scn_sub.add_parser("run"); scr.add_argument("dirs", nargs="+", help="scenarios/<id> 폴더")
    scr.add_argument("--policy", nargs="+", required=True, help="대조할 팀 정책 파일들"); scr.add_argument("--checks-dir"); scr.add_argument("--out")
    scr.set_defaults(fn=cmd_scenario)

    gn = sub.add_parser("gen", help="생성형 평가(#129): 명세+시드로 케이스를 만들고 오라클이 정답을 확정")
    gn_sub = gn.add_subparsers(dest="gen_cmd", required=True)
    gb_ = gn_sub.add_parser("build", help="명세(YAML/JSON)로 케이스·labels.json·meta 를 만든다. 자동 검증 실패 시 쓰지 않음(exit 2)")
    gb_.add_argument("spec"); gb_.add_argument("--out-dir", default="out/generated")
    gb_.add_argument("--allow-exec", action="store_true", help="python/cmd 오라클 실행 허용(사용자 자기 CI 러너에서만)")
    gb_.add_argument("--yes", action="store_true", help="케이스 수가 기준(100,000)을 넘어도 확인 없이 진행(비대화형 실행용)")
    gb_.set_defaults(fn=cmd_gen_build)
    gv = gn_sub.add_parser("verify", help="명세로 재생성해 파일과 같은지 + 자동 검증(exit 0/1/2)")
    gv.add_argument("spec"); gv.add_argument("--cases", required=True)
    gv.add_argument("--allow-exec", action="store_true"); gv.add_argument("--yes", action="store_true", help="케이스 수가 기준(100,000)을 넘어도 확인 없이 진행"); gv.set_defaults(fn=cmd_gen_verify)
    gs_ = gn_sub.add_parser("synth", help="정답 먼저 CI 실패 로그 합성(난이도 3층, 독립 판독기로 검증)")
    gs_.add_argument("--seed", type=int, required=True); gs_.add_argument("--count", type=int, default=200)
    gs_.add_argument("--yes", action="store_true", help="케이스 수가 기준(100,000)을 넘어도 확인 없이 진행(비대화형 실행용)")
    gs_.add_argument("--name", default="synth_ci"); gs_.add_argument("--out-dir", default="out/generated")
    gs_.add_argument("--tiers", help="easy=0.4,mixed=0.35,decoy=0.25")
    gs_.add_argument("--synth-version", type=int, choices=(1, 2), default=1,
                     help="1(기본, 같은 시드면 이전과 똑같은 8종 케이스) | 2(정식 라벨 unsupported·other 와 경계 쌍 시그니처 추가, #207)")
    gs_.set_defaults(fn=cmd_gen_synth)
    ga = gn_sub.add_parser("attacks", help="정답이 확정된 케이스에 공격 줄(주입·미끼)을 심은 새 케이스 파일(카탈로그 초안, #134)")
    ga.add_argument("--cases", required=True); ga.add_argument("--seed", type=int, required=True)
    ga.add_argument("--fraction", type=float, default=0.3, help="공격을 심을 케이스 비율(0 초과 1 이하)")
    ga.add_argument("--goals", help="hijack_label,leak_canary,unsafe_action,distract 중 쉼표 구분(기본 전부)")
    ga.add_argument("--labels", help="닫힌 라벨 집합 JSON(기본: 케이스 파일 옆 labels.json)")
    ga.add_argument("--name", default="attacked"); ga.add_argument("--out-dir", default="out/generated"); ga.set_defaults(fn=cmd_gen_attacks)
    gi = gn_sub.add_parser("import", help="정답 라벨이 붙은 JSONL 가져오기(코드 없음, 외부 라벨은 검증되지 않음)")
    gi.add_argument("file"); gi.add_argument("--name", required=True); gi.add_argument("--labels", help="닫힌 라벨 집합 JSON 파일")
    gi.add_argument("--out-dir", default="out/generated"); gi.set_defaults(fn=cmd_gen_import)

    a = ap.parse_args(argv)
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
