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
    total = sum(float(i["share"]) for i in items)
    if total <= 0:
        raise PanelError("share 합이 0 보다 커야 한다")
    raw = [(i["name"], n * float(i["share"]) / total) for i in items]
    base = {name: int(x) for name, x in raw}
    rest = n - sum(base.values())
    for name, x in sorted(raw, key=lambda t: (-(t[1] - int(t[1])), t[0]))[:rest]:
        base[name] += 1
    return [name for name, _ in raw for _ in range(base[name])]


def init(teams_path, n: int, seed: int, out_dir) -> dict:
    prof = json.loads(pathlib.Path(teams_path).read_text(encoding="utf-8"))
    for k in ("segments", "stacks", "risk_profiles", "constraints"):
        if not prof.get(k):
            raise PanelError(f"teams.json 에 {k} 가 없다")
    rng = random.Random(seed)
    cols = {}
    for k in ("segments", "stacks", "risk_profiles"):
        col = _alloc(prof[k], n)
        rng.shuffle(col)
        cols[k] = col
    cards = []
    for i in range(n):
        cons = rng.sample(prof["constraints"], k=min(2, len(prof["constraints"])))
        cards.append({"team_id": f"team-{i + 1:02d}", "segment": cols["segments"][i], "stack": cols["stacks"][i],
                      "risk_profile": cols["risk_profiles"][i], "constraints": cons})
    state = {"seed": seed, "n": n, "teams_file": str(teams_path), "cards": cards}
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "state.json").write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    return state


def _state(out_dir) -> dict:
    p = pathlib.Path(out_dir) / "state.json"
    if not p.exists():
        raise PanelError("먼저 init 을 실행한다")
    return json.loads(p.read_text(encoding="utf-8"))


def _scenario_ids(scn_root) -> list[str]:
    return sorted(p.parent.name for p in pathlib.Path(scn_root).glob("*/scenario.yaml"))


def prompts(out_dir, scn_root, batch: int = 10) -> list[list[str]]:
    st = _state(out_dir)
    pdir = pathlib.Path(out_dir) / "prompts"
    pdir.mkdir(parents=True, exist_ok=True)
    ids = _scenario_ids(scn_root)
    files = []
    for c in st["cards"]:
        tdir = pathlib.Path(out_dir) / "teams" / c["team_id"]
        body = f"""# 도입 팀 지시문: {c['team_id']}

너는 ARG(Agent Reliability Gate)를 처음 도입하려는 가상의 팀이다. 아래 카드대로 행동한다.
- 에이전트 종류: {c['segment']}
- CI·스택: {c['stack']}
- 기준 성향: {c['risk_profile']}
- 제약: {', '.join(c['constraints'])}

## 읽을 것(이것만)
- `README.md`, `docs/policy-authoring.md`, `examples/team-policies/`, `scenarios/*/scenario.yaml`(출처·변경 설명만. `expected` 는 다른 팀 기대이므로 무시)
- ARG 소스 코드(`arg/`)와 다른 팀 폴더는 읽지 않는다. 문서만으로 도입 가능한지 보려는 시험이다.

## 할 일(파일만 쓴다. ARG 를 실행하지 않는다)
1. `{tdir.as_posix()}/policy.yaml`: 너희 팀 정책. `inherit: org-baseline` 을 써도 된다(그 경우 `examples/team-policies/policies/` 기준).
   필요하면 `{tdir.as_posix()}/checks/*.yaml` 에 평가 템플릿을 쓴다.
2. `{tdir.as_posix()}/expected.json`: 시나리오마다 너희 정책 기준의 기대 판정.
   형식: {{"author": "{c['team_id']}", "expected": {{"<시나리오 id>": {{"decision": "pass|warn|fail|not_ready", "reason": "한 줄"}}}}}}
   시나리오 id: {', '.join(ids)}
3. `{tdir.as_posix()}/friction.json`: 막힌 점. 형식: {{"author": "{c['team_id']}", "items": [{{"step": "...", "doc_gap": "...", "blocker": true|false, "reason_code": "{'|'.join(REASON_CODES)}"}}]}}

## 금지
- ARG 실행, 결과 추측해서 맞추기, 다른 팀 파일 읽기. `author` 에는 반드시 `{c['team_id']}` 를 쓴다.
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
        if d.get("author") != team_id:
            errs.append(f"{name} author 가 {team_id} 가 아니다(진행자가 대신 쓴 답은 받지 않는다)")
        if name == "expected.json":
            exp = d.get("expected") or {}
            miss = [i for i in ids if i not in exp]
            bad = [i for i, v in exp.items() if not isinstance(v, dict) or v.get("decision") not in DECISIONS]
            if miss:
                errs.append(f"expected.json 에 없는 시나리오 {miss}")
            if bad:
                errs.append(f"expected.json 판정 값이 틀린 시나리오 {bad}")
        else:
            for it in d.get("items") or []:
                if set(FRICTION_FIELDS) - set(it) or it.get("reason_code") not in REASON_CODES:
                    errs.append("friction.json 항목 형식이 틀렸다")
                    break
    return errs


def check(out_dir, scn_root) -> dict:
    st = _state(out_dir)
    ids = _scenario_ids(scn_root)
    return {c["team_id"]: e for c in st["cards"] if (e := _check_team(pathlib.Path(out_dir) / "teams" / c["team_id"], c["team_id"], ids))}


def run(out_dir, scn_root, base_policies) -> dict:
    """팀 정책 검증과 시나리오 판정. 팀 파일이 형식 검사를 통과한 팀만 돈다."""
    import shutil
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
            rows = sc.run_all(scn_root, [work / "policies" / f"{tid}.yaml"], cdir)
        except (pol.PolicyError, sc.ScenarioError, ValueError) as e:
            entry["validation_error"] = str(e)[:300]
            res["teams"][tid] = entry
            continue
        for r in rows:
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
    fr = collections.Counter()
    for tid in teams:
        f = pathlib.Path(out_dir) / "teams" / tid / "friction.json"
        if f.exists():
            fr.update(it["reason_code"] for it in json.loads(f.read_text(encoding="utf-8")).get("items") or [])
    out = {"seed": st["seed"], "n_cards": st["n"], "excluded": r["excluded"], "n_run": len(teams),
           "validation_errors": sum(1 for t in teams.values() if t["validation_error"]),
           "expected_match": {"n": len(pairs), "match": sum(1 for s in pairs if s["match"])},
           "by_scenario_risk": {k: {rp: dict(c) for rp, c in v.items()} for k, v in by_scn.items()},
           "friction": dict(fr.most_common())}
    m = out["expected_match"]
    L = ["# 도입 팀 패널 결과", "", "> " + LIMITS, "",
         f"- 카드 {out['n_cards']}장(시드 {out['seed']}) · 형식 검사 제외 {len(out['excluded'])}팀 · 정책 검증 오류 {out['validation_errors']}팀",
         f"- 팀이 실행 전에 적은 기대 판정과 ARG 실제 판정 일치: {m['match']}/{m['n']}",
         f"- 막힌 점(reason_code): {out['friction'] or '없음'}", "", "## 시나리오별 · 기준 성향별 실제 판정", ""]
    for sid, v in sorted(out["by_scenario_risk"].items()):
        L.append(f"- `{sid}`: " + "; ".join(f"{rp} {dict(c)}" for rp, c in sorted(v.items())))
    (pathlib.Path(out_dir) / "results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    (pathlib.Path(out_dir) / "results.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init"); i.add_argument("--teams", required=True); i.add_argument("--n", type=int, default=8); i.add_argument("--seed", type=int, default=20261209)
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
            st = init(a.teams, a.n, a.seed, a.out)
            print(f"팀 카드 {st['n']}장(시드 {st['seed']}) -> {a.out}/state.json")
        elif a.cmd == "prompts":
            for k, b in enumerate(prompts(a.out, a.scenarios), 1):
                print(f"묶음 {k}: " + " ".join(b))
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
