"""시뮬레이션 도입 팀 패널 도구(피드백 1: 다른 팀·다른 과제에서 재현). 표준 라이브러리 + ARG 자체 코드만 쓴다. 네트워크·모델 호출 없음.

방식 출처: founder-skill(https://github.com/Jakeschincariol/founder-skill, MIT)의 founder-consumer 패널 **방식**을 참고해 새로 작성했다
(코드를 옮기지 않았다). 가져온 것: 시드 고정 카드 분배(최대 나머지 방식으로 비율을 정확히), 팀마다 지시문 파일 하나,
답 파일 형식 검사와 재시도, 집계는 도구가 파일로만, 한계 명시.

절차(.claude/skills/arg-adoption-panel/SKILL.md)
  init    팀 프로필(teams.json)에서 팀 카드 N장을 시드 고정으로 나눈다 -> panel/state.json
  prompts 팀마다 지시문 파일(panel/prompts/<team>.md). 진행자가 묶음별로 서브에이전트를 띄운다(이 도구는 띄우지 않는다)
  check   빠지거나 형식이 틀린 답 파일 목록(그 팀만 다시). 진행자가 팀 대신 파일을 쓰면 안 된다(author 필드 검사)
  run     ARG 코드가 팀 정책을 검증하고, 통과한 정책으로 시나리오마다 실제 결정을 낸다(저장된 출력, 오프라인)
  tally   결과 파일만 세어 panel/results.md, results.json 을 쓴다. 맨 위에 한계 문단

한계: 시뮬레이션 팀은 실제 팀이 아니다. 외부 실사용 0곳이라는 사실은 바뀌지 않는다. 모델은 문서에 우호적으로 기우는
경향이 있어 '도입 가능' 비율은 상한으로 읽는다.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import random
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DECISIONS = ("pass", "warn", "fail", "not_ready")
FRICTION_FIELDS = ("step", "doc_gap", "blocker", "reason_code")
REASON_CODES = ("doc_missing", "doc_unclear", "schema_error", "feature_missing", "data_unavailable", "other")
LIMITS = ("**한계**: 시뮬레이션 팀은 실제 팀이 아니다. 외부 실사용 0곳이라는 사실은 바뀌지 않는다(#341). "
          "모델은 문서에 우호적으로 기우는 경향이 있어 '도입 가능' 비율은 상한으로 읽는다. "
          "협력 팀 저장소 한 곳에 observe 로 적용하는 것을 대신하지 못한다.")


class PanelError(ValueError):
    pass


def _alloc(items: list[dict], n: int) -> list[str]:
    """share 비율대로 n 칸을 나눈다(최대 나머지 방식). 합이 정확히 n."""
    for i in items:
        v = i.get("share")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v < float("inf"):
            raise PanelError(f"share 는 0 이상 숫자여야 한다: {i.get('name')}={v!r}")
    total = sum(float(i["share"]) for i in items)
    if total <= 0:
        raise PanelError("share 합이 0 보다 커야 한다")
    raw = [(i["name"], n * float(i["share"]) / total) for i in items]
    base = {name: int(x) for name, x in raw}
    rest = n - sum(base.values())
    for name, x in sorted(raw, key=lambda t: (-(t[1] - int(t[1])), t[0]))[:rest]:
        base[name] += 1
    return [name for name, _ in raw for _ in range(base[name])]


MODEL_MIX = (("opus", 3), ("haiku", 6))   # 나머지는 sonnet. 팀 30 기준: opus 3, haiku 6, sonnet 21. 30 이 아니면 비율로 줄인다
PER_TEAM_SCENARIOS = 3


def _models(n: int, rng) -> list[str]:
    k_opus, k_haiku = (3, 6) if n >= 30 else (max(1, round(n * 0.1)), max(1, round(n * 0.2)))
    m = ["opus"] * k_opus + ["haiku"] * k_haiku
    m += ["sonnet"] * (n - len(m))
    rng.shuffle(m)
    return m


def _assign_scenarios(n: int, ids: list[str], rng, k: int = PER_TEAM_SCENARIOS) -> list[list[str]]:
    """팀마다 시나리오 k개. 모든 시나리오가 고르게 나오도록 섞은 목록을 이어 붙여 나눈다(한 팀에 중복 없음)."""
    out, pool = [], []
    for _ in range(n):
        while len(pool) < k:
            ch = ids[:]
            rng.shuffle(ch)
            pool += ch
        pick = []
        for x in list(pool):
            if x not in pick:
                pick.append(x)
            if len(pick) == k:
                break
        for x in pick:
            pool.remove(x)
        out.append(sorted(pick))
    return out


def init(teams_path, n: int, seed: int, out_dir, scn_root=None) -> dict:
    # 이전 답이 남은 폴더에 카드를 새로 나누면 다른 시드의 답이 새 카드의 답으로 집계된다
    if any((pathlib.Path(out_dir) / "teams").glob("*/*")) or (pathlib.Path(out_dir) / "run.json").exists():
        raise PanelError(f"{out_dir} 에 이전 팀 답이나 결과가 있다. 다른 --out 을 쓰거나 이전 폴더를 옮긴 뒤 다시 한다")
    try:
        prof = json.loads(pathlib.Path(teams_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise PanelError(f"{teams_path} 를 읽지 못했다: {e}") from None
    if not isinstance(prof, dict):
        raise PanelError(f"{teams_path} 는 JSON 객체여야 한다")
    for k in ("segments", "stacks", "risk_profiles", "constraints"):
        if not prof.get(k):
            raise PanelError(f"teams.json 에 {k} 가 없다")
    rng = random.Random(seed)
    cols = {}
    for k in ("segments", "stacks", "risk_profiles"):
        col = _alloc(prof[k], n)
        rng.shuffle(col)
        cols[k] = col
    models = _models(n, rng)
    ids = _scenario_ids(scn_root or ROOT / "scenarios")
    scn = _assign_scenarios(n, ids, rng)
    seg_co = {s["name"]: s.get("companies") or [s["name"]] for s in prof["segments"]}
    seen: dict[str, int] = {}
    cards = []
    for i in range(n):
        cons = rng.sample(prof["constraints"], k=min(2, len(prof["constraints"])))
        seg = cols["segments"][i]
        k = seen.get(seg, 0)
        seen[seg] = k + 1
        cards.append({"team_id": f"team-{i + 1:02d}", "segment": seg, "company": seg_co[seg][k % len(seg_co[seg])],
                      "stack": cols["stacks"][i], "risk_profile": cols["risk_profiles"][i], "constraints": cons,
                      "model": models[i], "scenarios": scn[i]})
    state = {"seed": seed, "n": n, "teams_file": str(teams_path), "model_mix": {m: models.count(m) for m in sorted(set(models))}, "cards": cards}
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "state.json").write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    return state


def _pool(scn_root, pool_prefixes) -> list[str]:
    ids = _scenario_ids(scn_root)
    if not pool_prefixes:
        return ids
    sel = [i for i in ids if any(i == p or i.startswith(p + "-") for p in pool_prefixes)]
    if len(sel) < PER_TEAM_SCENARIOS:
        raise PanelError(f"시나리오 풀이 {PER_TEAM_SCENARIOS}개보다 적다: {sel}")
    return sel


def reassign(out_dir, scn_root, first_team: int, pool_prefixes, seed: int) -> list[str]:
    """first_team 번호 이후 팀들의 시나리오를 풀에서 다시 배정한다(아직 돌리지 않은 팀만 대상으로 쓴다). 모델 호출 없음."""
    st = _state(out_dir)
    rng = random.Random(seed + 11)
    targets = [c for c in st["cards"] if int(c["team_id"].split("-")[1]) >= first_team]
    scn = _assign_scenarios(len(targets), _pool(scn_root, pool_prefixes), rng)
    for c, s in zip(targets, scn):
        c["scenarios"] = s
    (pathlib.Path(out_dir) / "state.json").write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    return [c["team_id"] for c in targets]


def add_api(out_dir, teams_path, scn_root, spec: dict[str, int], seed: int, pool_prefixes=None) -> list[str]:
    """API 모델 팀 카드를 기존 state 뒤에 붙인다. spec 예: {"openai:gpt-6-luna": 6, "upstage:solar-pro4": 6}. 모델 호출 없음."""
    st = _state(out_dir)
    prof = json.loads(pathlib.Path(teams_path).read_text(encoding="utf-8"))
    n = sum(spec.values())
    rng = random.Random(seed + 7)
    cols = {}
    for k in ("segments", "stacks", "risk_profiles"):
        col = _alloc(prof[k], n)
        rng.shuffle(col)
        cols[k] = col
    models = [m for m, c in sorted(spec.items()) for _ in range(c)]
    rng.shuffle(models)
    scn = _assign_scenarios(n, _pool(scn_root, pool_prefixes), rng)
    seg_co = {s["name"]: s.get("companies") or [s["name"]] for s in prof["segments"]}
    seen: dict[str, int] = {}
    new = []
    for i in range(n):
        seg = cols["segments"][i]
        k = seen.get(seg, 0) + 1          # 앞의 30팀과 겹치지 않게 한 칸 건너뛴다
        seen[seg] = k
        tid = f"team-{len(st['cards']) + 1:02d}"
        card = {"team_id": tid, "segment": seg, "company": seg_co[seg][(k + 1) % len(seg_co[seg])], "stack": cols["stacks"][i],
                "risk_profile": cols["risk_profiles"][i], "constraints": rng.sample(prof["constraints"], k=2),
                "model": models[i], "scenarios": scn[i]}
        st["cards"].append(card)
        new.append(tid)
    st["n"] = len(st["cards"])
    st["model_mix"] = {m: sum(1 for c in st["cards"] if c["model"] == m) for m in sorted({c["model"] for c in st["cards"]})}
    (pathlib.Path(out_dir) / "state.json").write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    return new


def _state(out_dir) -> dict:
    p = pathlib.Path(out_dir) / "state.json"
    if not p.exists():
        raise PanelError("먼저 init 을 실행한다")
    return json.loads(p.read_text(encoding="utf-8"))


def _scenario_ids(scn_root) -> list[str]:
    return sorted(p.parent.name for p in pathlib.Path(scn_root).glob("*/scenario.yaml"))


def _write_public_scenarios(out_dir, scn_root) -> pathlib.Path:
    """팀에게 보여줄 시나리오 설명. `expected`(다른 팀 기대 판정)와 팀 정책 이름은 뺀다 — 독립성 오염을 막는다."""
    import yaml
    sdir = pathlib.Path(out_dir) / "scenarios_public"
    sdir.mkdir(parents=True, exist_ok=True)
    for y in sorted(pathlib.Path(scn_root).glob("*/scenario.yaml")):
        d = yaml.safe_load(y.read_text(encoding="utf-8"))
        src = d.get("source") or {}
        body = (f"# {d['id']}\n\n- 제목: {d.get('title')}\n- 출처({src.get('kind')}): {src.get('url', '출처 없음(가상)')}\n"
                f"- 사건 요약: {src.get('summary', '가상 시나리오')}\n- 이 PR 의 변경: {d.get('change')}\n"
                f"- 과제: {d.get('task')}, 반복 {d.get('repeats')}회\n- 모델: base={d.get('models', {}).get('base')}, head={d.get('models', {}).get('head')}\n")
        (sdir / f"{d['id']}.md").write_text(body, encoding="utf-8")
    return sdir


def prompts(out_dir, scn_root, batch: int = 10) -> list[list[str]]:
    st = _state(out_dir)
    pdir = pathlib.Path(out_dir) / "prompts"
    pdir.mkdir(parents=True, exist_ok=True)
    ids = _scenario_ids(scn_root)
    sdir = _write_public_scenarios(out_dir, scn_root)
    files = []
    for c in st["cards"]:
        tdir = pathlib.Path(out_dir) / "teams" / c["team_id"]
        scn_files = ", ".join(f"`{(sdir / (s + '.md')).resolve().as_posix()}`" for s in c["scenarios"])
        body = f"""# 도입 팀 지시문: {c['team_id']}

너는 ARG(Agent Reliability Gate)를 처음 도입하려는 가상의 팀이다. 아래 카드대로 행동한다.
- 회사: {c['company']}
- 에이전트 종류: {c['segment']}
- CI·스택: {c['stack']}
- 기준 성향: {c['risk_profile']}
- 제약: {', '.join(c['constraints'])}
- 회사 사정에 맞게 현실적으로 판단한다(규제·규모·인력).

## 읽을 것(이것만)
- `README.md`, `docs/policy-authoring.md`, `docs/adoption-burden-and-no-partner-logs.md`, `examples/team-policies/`(**`examples/team-policies/README.md` 는 읽지 않는다**)
- 너희 팀이 겪는 PR 시나리오 설명(이 파일들만, 다른 시나리오 파일·`scenarios/` 폴더는 읽지 않는다): {scn_files}
- ARG 소스 코드(`arg/`)와 다른 팀 폴더는 읽지 않는다. 문서만으로 도입 가능한지 보려는 시험이다.

## 할 일(파일만 쓴다. ARG 를 실행하지 않는다)
1. `{tdir.as_posix()}/policy.yaml`: 너희 팀 정책. `inherit: org-baseline` 을 써도 된다(그 경우 `examples/team-policies/policies/` 기준).
   필요하면 `{tdir.as_posix()}/checks/*.yaml` 에 평가 템플릿을 쓴다.
2. `{tdir.as_posix()}/expected.json`: 시나리오마다 너희 정책 기준의 기대 판정.
   기대 판정은 **정책 승인이 끝났다고 가정한 값**으로 적는다(시나리오 재현이 그렇게 돌린다). 승인 전 상태의 `not_ready` 는 적지 않는다.
   형식: {{"author": "{c['team_id']}", "expected": {{"<시나리오 id>": {{"decision": "pass|warn|fail|not_ready", "reason": "한 줄"}}}}}}
   시나리오 id(이 {len(c['scenarios'])}개만): {', '.join(c['scenarios'])}
3. `{tdir.as_posix()}/friction.json`: 막힌 점. 형식: {{"author": "{c['team_id']}", "items": [{{"step": "...", "doc_gap": "...", "blocker": true|false, "reason_code": "{'|'.join(REASON_CODES)}"}}]}}

## 금지
- ARG 실행, 결과 추측해서 맞추기, 다른 팀 파일 읽기, `scenarios/` 폴더 읽기(정답이 들어 있다). `author` 에는 반드시 `{c['team_id']}` 를 쓴다.
"""
        f = pdir / f"{c['team_id']}.md"
        f.write_text(body, encoding="utf-8")
        files.append(str(f))
    return [files[i:i + batch] for i in range(0, len(files), batch)]


def _check_team(tdir: pathlib.Path, team_id: str, ids: list[str]) -> list[str]:
    errs = []
    if not (tdir / "policy.yaml").exists():
        errs.append("policy.yaml 없음")
    for name in ("expected.json", "friction.json"):
        p = tdir / name
        if not p.exists():
            errs.append(f"{name} 없음")
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            errs.append(f"{name} JSON 아님")
            continue
        if not isinstance(d, dict):
            errs.append(f"{name} 은 JSON 객체여야 한다")
            continue
        if d.get("author") != team_id:
            errs.append(f"{name} author 가 {team_id} 가 아니다(진행자가 대신 쓴 답은 받지 않는다)")
        if name == "expected.json":
            exp = d.get("expected") or {}
            if not isinstance(exp, dict):
                errs.append("expected.json 의 expected 는 객체여야 한다")
                continue
            miss = [i for i in ids if i not in exp]
            bad = [i for i, v in exp.items() if not isinstance(v, dict) or v.get("decision") not in DECISIONS]
            if miss:
                errs.append(f"expected.json 에 없는 시나리오 {miss}")
            if bad:
                errs.append(f"expected.json 판정 값이 틀린 시나리오 {bad}")
        else:
            items = d.get("items") or []
            for it in items if isinstance(items, list) else [None]:
                if not isinstance(it, dict) or set(FRICTION_FIELDS) - set(it) or it.get("reason_code") not in REASON_CODES:
                    errs.append("friction.json 항목 형식이 틀렸다")
                    break
    return errs


def check(out_dir, scn_root) -> dict:
    st = _state(out_dir)
    ids = _scenario_ids(scn_root)
    return {c["team_id"]: e for c in st["cards"] if (e := _check_team(pathlib.Path(out_dir) / "teams" / c["team_id"], c["team_id"], c["scenarios"]))}


def run(out_dir, scn_root, base_policies) -> dict:
    """팀 정책 검증과 시나리오 판정. 팀 파일이 형식 검사를 통과한 팀만 돈다."""
    import shutil
    import yaml
    from arg import policy as pol
    from arg import scenario as sc
    st = _state(out_dir)
    bad = check(out_dir, scn_root)
    res = {"excluded": sorted(bad), "teams": {}}
    for c in st["cards"]:
        tid = c["team_id"]
        if tid in bad:
            continue
        tdir = pathlib.Path(out_dir) / "teams" / tid
        work = pathlib.Path(out_dir) / "work" / tid
        if work.exists():
            shutil.rmtree(work)
        (work / "policies").mkdir(parents=True)
        for f in pathlib.Path(base_policies).glob("*.y*ml"):
            shutil.copy(f, work / "policies" / f.name)
        shutil.copy(tdir / "policy.yaml", work / "policies" / f"{tid}.yaml")
        cdir = work / "checks"
        shutil.copytree(pathlib.Path(base_policies).parent / "checks", cdir)
        for f in (tdir / "checks").glob("*") if (tdir / "checks").exists() else []:
            shutil.copy(f, cdir / f.name)
        exp = json.loads((tdir / "expected.json").read_text(encoding="utf-8"))["expected"]
        entry = {"card": c, "validation_error": None, "scenarios": {}}
        try:
            raw = yaml.safe_load((tdir / "policy.yaml").read_text(encoding="utf-8")) or {}
            inh = raw.get("inherit") if isinstance(raw, dict) else None
            by_path = isinstance(inh, str) and ("/" in inh or "\\" in inh or inh.endswith((".yaml", ".yml")))
            # 경로로 상속하는 정책은 팀 폴더에서 그대로 읽는다(상대 경로가 팀이 쓴 위치 기준이어야 하므로). 이름으로 상속하면 기존대로 조직 정책 옆에 둔다
            policy_path = (tdir / "policy.yaml") if by_path else (work / "policies" / f"{tid}.yaml")
            rows = sc.run_all(scn_root, [policy_path], cdir)
        except (pol.PolicyError, sc.ScenarioError, ValueError, yaml.YAMLError) as e:
            entry["validation_error"] = str(e)[:300]
            res["teams"][tid] = entry
            continue
        for r in rows:
            if r["scenario"] not in c["scenarios"]:
                continue
            got = next(iter(r["results"].values()))
            want = (exp.get(r["scenario"]) or {}).get("decision")
            entry["scenarios"][r["scenario"]] = {"expected": want, "actual": got["decision"], "match": want == got["decision"],
                                                 "requires_approval": got["requires_approval"]}
        res["teams"][tid] = entry
    (pathlib.Path(out_dir) / "run.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def tally(out_dir) -> dict:
    import collections
    st = _state(out_dir)
    p = pathlib.Path(out_dir) / "run.json"
    if not p.exists():
        raise PanelError("먼저 run 을 실행한다")
    r = json.loads(p.read_text(encoding="utf-8"))
    teams = r["teams"]
    valid = [t for t in teams.values() if not t["validation_error"]]
    pairs = [s for t in valid for s in t["scenarios"].values()]
    by_scn = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    for t in valid:
        for sid, s in t["scenarios"].items():
            by_scn[sid][t["card"]["risk_profile"]][s["actual"]] += 1
    by_model = collections.defaultdict(lambda: [0, 0])
    for t in valid:
        for s in t["scenarios"].values():
            by_model[t["card"]["model"]][0] += 1
            by_model[t["card"]["model"]][1] += 1 if s["match"] else 0
    fr = collections.Counter()
    for tid in teams:
        f = pathlib.Path(out_dir) / "teams" / tid / "friction.json"
        if f.exists():
            fr.update(it["reason_code"] for it in json.loads(f.read_text(encoding="utf-8")).get("items") or [])
    out = {"seed": st["seed"], "n_cards": st["n"], "excluded": r["excluded"], "n_run": len(teams),
           "validation_errors": sum(1 for t in teams.values() if t["validation_error"]),
           "expected_match": {"n": len(pairs), "match": sum(1 for s in pairs if s["match"])},
           "by_scenario_risk": {k: {rp: dict(c) for rp, c in v.items()} for k, v in by_scn.items()},
           "match_by_model": {m: {"n": v[0], "match": v[1]} for m, v in sorted(by_model.items())},
           "model_mix": st.get("model_mix"),
           "friction": dict(fr.most_common())}
    m = out["expected_match"]
    L = ["# 도입 팀 패널 결과", "", "> " + LIMITS, "",
         f"- 카드 {out['n_cards']}장(시드 {out['seed']}) · 형식 검사 제외 {len(out['excluded'])}팀 · 정책 검증 오류 {out['validation_errors']}팀",
         f"- 팀이 실행 전에 적은 기대 판정과 ARG 실제 판정 일치: {m['match']}/{m['n']}",
         f"- 모델별 일치: " + ", ".join(f"{k} {v['match']}/{v['n']}" for k, v in out["match_by_model"].items()) + f" (팀 배정 {out['model_mix']})",
         f"- 막힌 점(reason_code): {out['friction'] or '없음'}", "", "## 시나리오별 · 기준 성향별 실제 판정", ""]
    for sid, v in sorted(out["by_scenario_risk"].items()):
        L.append(f"- `{sid}`: " + "; ".join(f"{rp} {dict(c)}" for rp, c in sorted(v.items())))
    (pathlib.Path(out_dir) / "results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    (pathlib.Path(out_dir) / "results.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init"); i.add_argument("--teams", required=True); i.add_argument("--n", type=int, default=8); i.add_argument("--seed", type=int, default=20261209); i.add_argument("--scenarios", default=str(ROOT / "scenarios"))
    aa = sub.add_parser("add-api"); aa.add_argument("--teams", required=True); aa.add_argument("--scenarios", default=str(ROOT / "scenarios"))
    aa.add_argument("--spec", required=True, help='예: openai:gpt-6-luna=6,upstage:solar-pro4=6'); aa.add_argument("--seed", type=int, default=20261209); aa.add_argument("--pool", default="", help="시나리오 풀 접두사(쉼표). 예: s9,s10,s16")
    ra = sub.add_parser("reassign"); ra.add_argument("--scenarios", default=str(ROOT / "scenarios")); ra.add_argument("--from-team", type=int, required=True)
    ra.add_argument("--pool", default="", help="시나리오 풀 접두사(쉼표)"); ra.add_argument("--seed", type=int, default=20261209)
    for name in ("prompts", "check", "run", "tally"):
        s = sub.add_parser(name)
        if name != "tally":
            s.add_argument("--scenarios", default=str(ROOT / "scenarios"))
        if name == "run":
            s.add_argument("--base-policies", default=str(ROOT / "examples" / "team-policies" / "policies"))
    for s in sub.choices.values():
        s.add_argument("--out", default="panel")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "init":
            st = init(a.teams, a.n, a.seed, a.out, a.scenarios)
            print(f"팀 카드 {st['n']}장(시드 {st['seed']}) -> {a.out}/state.json")
        elif a.cmd == "add-api":
            spec = {k: int(v) for k, v in (x.split("=") for x in a.spec.split(","))}
            print("추가된 팀: " + " ".join(add_api(a.out, a.teams, a.scenarios, spec, a.seed, [x for x in a.pool.split(",") if x])))
        elif a.cmd == "reassign":
            print("다시 배정한 팀: " + " ".join(reassign(a.out, a.scenarios, a.from_team, [x for x in a.pool.split(",") if x], a.seed)))
        elif a.cmd == "prompts":
            for k, b in enumerate(prompts(a.out, a.scenarios), 1):
                print(f"묶음 {k}: " + " ".join(b))
            st = _state(a.out)
            print("모델 배정: " + ", ".join(f"{c['team_id']}={c['model']}" for c in st["cards"]))
        elif a.cmd == "check":
            bad = check(a.out, a.scenarios)
            print(json.dumps(bad, ensure_ascii=False, indent=1) if bad else "모든 팀 파일 형식 통과")
            return 1 if bad else 0
        elif a.cmd == "run":
            r = run(a.out, a.scenarios, a.base_policies)
            print(f"실행 {len(r['teams'])}팀, 제외 {len(r['excluded'])}팀 -> {a.out}/run.json")
        else:
            print((pathlib.Path(a.out) / "results.md").read_text(encoding="utf-8") if tally(a.out) else "")
    except PanelError as e:
        print(f"panel: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
