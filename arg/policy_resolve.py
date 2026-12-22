"""팀 정책 해석(피드백 2: 평가와 결정을 나누고 기준은 도입 팀이 정한다). LiteLLM 정책 엔진의 설정 형식과 개념을 따른다.

LiteLLM(`litellm/proxy/policy_engine`)과 대응
- guardrail            -> 평가 템플릿(check, arg/checks.py): 무엇을 어떤 증거로 검사하나
- policies.<p>.inherit -> `inherit`: 기본 정책을 물려받는다(사슬 깊이 상한 MAX_DEPTH, 순환은 오류)
- guardrails.add/remove-> `rules: {add, remove, override}`: 물려받은 규칙에 더하고 빼고 값을 바꾼다
- pipeline on_fail     -> 규칙 `severity`(fail | warn | require_approval)와 정책 `on_warn`
- policy_attachments   -> `attachments.yaml`: 저장소·대상 브랜치·변경 경로·태그별로 어느 정책을 쓸지, priority·default
LiteLLM 에 없고 ARG 가 더한 것
- `locked: true` 규칙: 팀 정책이 빼거나 완화할 수 없다(조직 기본 정책이 지정). PR 이 정책 파일을 고쳐 차단을 끄는 것을 막는다(#349)
- `allow_team_observe`: 루트 정책이 허락해야 팀 정책이 observe(비차단)를 켤 수 있다(기본 false)
- 해석 결과(평평한 version 1 정책) 전체의 지문과 상속 사슬·평가 템플릿 지문을 결정에 남긴다(#338 버전별 집계의 재료)

LiteLLM 정책 엔진을 그대로 쓰지 않는 이유: LiteLLM 정책은 게이트웨이를 지나는 모델 호출 요청 한 건에 붙고 범위가 팀·키·모델이다.
ARG 가 결정하는 대상은 PR 의 변경 전후 비교 한 건이고 범위가 저장소·브랜치·경로다.

병합 순서: 부모 규칙 -> remove -> override -> add. 결과에 같은 지표가 두 번 남으면 오류다.
승인(approval): 자식이 approval 을 적으면 자식 것을 쓴다. 자식이 규칙을 바꿨는데(override·add·remove) approval 을 적지 않으면
부모의 데이터셋 승인은 물려받되 thresholds_approved 는 false 가 된다(팀이 바꾼 기준은 팀이 승인해야 한다).
"""
from __future__ import annotations

import copy
import fnmatch
import hashlib
import json
import pathlib

import yaml

from . import checks as chk_mod
from . import policy as pol

MAX_DEPTH = 5
# 자식이 덮어쓸 수 있는 최상위 키(얕은 덮어쓰기). rules·approval·checks·mode 는 따로 처리한다
SCALAR_KEYS = ("require_comparable", "on_warn", "improvement", "small_drop", "noise_method", "noninferiority", "budget", "description",
               "judge_reliability", "human_review", "observe_integrity", "allowed_models", "approvers", "sample_size")
TEAM_KEYS = {"version", "name", "inherit", "rules", "approval", "checks", "mode", "allow_team_observe", *SCALAR_KEYS}
# 규칙을 완화하는 방향: 허용 하락·증가·최대값은 커지면 완화, 최소값은 작아지면 완화
_LOOSER = {"max_drop_pp": 1, "max_increase_pct": 1, "max_value": 1, "min_value": -1}
_SEV_RANK = {"fail": 2, "require_approval": 1, "warn": 0}


_SAMPLE_RANK = {"fail": 4, "not_ready": 3, "require_approval": 2, "warn": 1, "none": 0}


def _sample_size_loosens(root_cfg, child_cfg) -> bool:
    """팀의 sample_size 가 조직 기본보다 하락 규칙을 약하게 하는가(근거 부족으로 보는 범위가 넓거나, 그때의 동작이 약하거나)."""
    if not child_cfg:
        return False
    if not root_cfg:
        return True
    rm, cm = root_cfg.get("min_worse_cases", 2), child_cfg.get("min_worse_cases", 2)
    ra, ca = root_cfg.get("on_inconclusive", "require_approval"), child_cfg.get("on_inconclusive", "require_approval")
    return cm > rm or _SAMPLE_RANK.get(ca, 0) < _SAMPLE_RANK.get(ra, 0)


def _read(path: pathlib.Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise pol.PolicyError(f"정책 파일을 읽지 못했다: {path.name}: {e}") from None
    except yaml.YAMLError as e:
        raise pol.PolicyError(f"{path.name}: YAML 문법 오류: {e}\n  "
                              "`rules:` 아래는 `add:`/`remove:`/`override:` 키이고, `add:` 아래 항목은 `- metric: ...` 처럼 "
                              "들여 쓴 목록이다. 설명 문장은 `#` 주석으로만 넣는다(docs/policy-authoring.md 7.12)") from None
    if not isinstance(data, dict):
        raise pol.PolicyError(f"{path.name}: 정책은 매핑이어야 한다")
    return data


def _path_hint(name: str, policy_dir: pathlib.Path) -> str:
    """`../` 단계 수를 잘못 센 경우를 돕는다: 같은 파일 이름을 상위 폴더에서 찾으면 맞는 상대 경로를 알려 준다(패널 4차 최다 막힘)."""
    parts = pathlib.PurePath(name).parts
    wrote_up = sum(1 for x in parts if x == "..")
    rest = pathlib.PurePath(*[x for x in parts if x != ".."]) if any(x != ".." for x in parts) else None
    if rest is not None:
        anchor = policy_dir.resolve()
        for up in range(0, 7):
            if up != wrote_up and (anchor / rest).is_file():
                return f". 같은 파일이 있다: inherit: {'../' * up}{rest.as_posix()}"
            anchor = anchor.parent
    return ". 이 정책 파일이 있는 폴더의 상위 6단계 안에서도 찾지 못했다(`inherit` 경로는 이 정책 파일이 있는 폴더 기준 상대 경로)"


def _find(name: str, policy_dir: pathlib.Path) -> pathlib.Path:
    if "/" in name or "\\" in name or name.endswith((".yaml", ".yml")):     # 경로로 가리킨다: 이 정책 파일이 있는 폴더 기준 상대 경로
        rel = pathlib.PurePath(name)
        if rel.is_absolute() or rel.drive or name.startswith(("/", "\\")):
            raise pol.PolicyError(f"inherit 경로 {name!r} 는 상대 경로여야 한다(이 정책 파일이 있는 폴더 기준)")
        p = (policy_dir / name)
        if p.is_file():
            return p
        raise pol.PolicyError(f"상속할 정책 파일 {name!r} 를 {policy_dir} 기준으로 찾지 못했다" + _path_hint(name, policy_dir))
    for ext in (".yaml", ".yml"):
        p = policy_dir / f"{name}{ext}"
        if p.is_file():
            return p
    for p in sorted(policy_dir.glob("*.y*ml")):       # 파일 이름과 정책 name 이 다를 수 있다
        try:
            if (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("name") == name:
                return p
        except (OSError, yaml.YAMLError, AttributeError):
            continue
    raise pol.PolicyError(f"상속할 정책 {name!r} 를 {policy_dir} 에서 찾지 못했다")


def _chain(path: pathlib.Path) -> list[tuple[pathlib.Path, dict]]:
    """[루트, ..., 자신] 순서의 (경로, 원본) 목록."""
    out, seen = [], set()
    cur, data = path, _read(path)
    while True:
        key = str(cur.resolve())
        if key in seen:
            raise pol.PolicyError(f"상속이 순환한다: {' -> '.join(d.get('name', '?') for _, d in reversed(out))} -> {data.get('name')}")
        seen.add(key)
        out.append((cur, data))
        if len(out) > MAX_DEPTH:
            raise pol.PolicyError(f"상속 깊이가 {MAX_DEPTH} 를 넘는다")
        parent = data.get("inherit")
        if parent is None:
            break
        if not isinstance(parent, str) or not parent:
            raise pol.PolicyError(f"{cur.name}: inherit 은 정책 이름 문자열이어야 한다")
        cur = _find(parent, cur.parent)
        data = _read(cur)
    return list(reversed(out))


def _rule_ops(rules, where: str) -> dict:
    if not isinstance(rules, dict) or set(rules) - {"add", "remove", "override"}:
        raise pol.PolicyError(f"{where}: inherit 을 쓰는 정책의 rules 는 add, remove, override 만 가진 매핑이어야 한다")
    add, rem, ovr = rules.get("add") or [], rules.get("remove") or [], rules.get("override") or []
    if not isinstance(add, list) or not isinstance(ovr, list) or not all(isinstance(r, dict) and isinstance(r.get("metric"), str) for r in add + ovr):
        raise pol.PolicyError(f"{where}: rules.add 와 rules.override 는 metric 이 있는 규칙 목록이어야 한다")
    if not isinstance(rem, list) or not all(isinstance(m, str) for m in rem):
        raise pol.PolicyError(f"{where}: rules.remove 는 지표 이름 목록이어야 한다")
    return {"add": add, "remove": rem, "override": ovr}


def _threshold(rule: dict):
    ks = [k for k in pol.THRESHOLD_KEYS if k in rule]
    return (ks[0], rule[ks[0]]) if len(ks) == 1 else (None, None)


def _looser(old: dict, new: dict) -> str | None:
    """new 가 old 보다 완화됐으면 이유, 아니면 None."""
    ok, ov = _threshold(old)
    nk, nv = _threshold(new)
    if nk != ok:
        return f"기준 종류를 바꿨다({ok} -> {nk})"
    if isinstance(ov, (int, float)) and isinstance(nv, (int, float)) and (nv - ov) * _LOOSER[nk] > 0:
        return f"{nk} {ov} -> {nv}"
    if _SEV_RANK[new.get("severity", "fail")] < _SEV_RANK[old.get("severity", "fail")]:
        return f"severity {old.get('severity', 'fail')} -> {new.get('severity', 'fail')}"
    if new.get("optional", False) and not old.get("optional", False):
        return "optional 로 바꿨다"
    if old.get("required") and not new.get("required", old.get("required")):
        return "required 를 껐다"
    for k in ("when_missing",):
        if k in new and new[k] != old.get(k, "skip") and old.get(k) in ("not_ready", "warn") and new[k] == "skip":
            return f"{k} -> skip"
    return None


def _merge_rules(parent: list[dict], ops: dict, where: str) -> list[dict]:
    rules = [copy.deepcopy(r) for r in parent]
    by = {r["metric"]: r for r in rules}
    for m in ops["remove"]:
        if m not in by:
            raise pol.PolicyError(f"{where}: rules.remove 의 {m} 는 물려받은 규칙에 없다")
        if by[m].get("locked"):
            raise pol.PolicyError(f"{where}: {m} 규칙은 locked 라 뺄 수 없다(조직 기본 정책이 고정)")
        rules = [r for r in rules if r["metric"] != m]
        del by[m]
    for o in ops["override"]:
        m = o["metric"]
        if m not in by:
            raise pol.PolicyError(f"{where}: rules.override 의 {m} 는 물려받은 규칙에 없다(새 규칙은 add 로)")
        old = by[m]
        new = {k: v for k, v in old.items() if k not in pol.THRESHOLD_KEYS} if any(k in o for k in pol.THRESHOLD_KEYS) else dict(old)
        new.update(o)
        if old.get("locked"):
            why = _looser(old, new)
            if why:
                raise pol.PolicyError(f"{where}: {m} 규칙은 locked 라 완화할 수 없다({why})")
            new["locked"] = True
        rules[rules.index(old)] = new
        by[m] = new
    for a in ops["add"]:
        if a["metric"] in by:
            raise pol.PolicyError(f"{where}: rules.add 의 {a['metric']} 는 이미 있다(값을 바꾸려면 override)")
        rules.append(copy.deepcopy(a))
        by[a["metric"]] = rules[-1]
    return rules


def _checks_dir(policy_dir: pathlib.Path, checks_dir) -> pathlib.Path:
    if checks_dir:
        return pathlib.Path(checks_dir)
    for c in (policy_dir / "checks", policy_dir.parent / "checks"):
        if c.is_dir():
            return c
    return policy_dir.parent / "checks"


def _checks_dirs(chain, checks_dir) -> list[pathlib.Path]:
    """평가 템플릿을 찾을 폴더 목록. --checks-dir 가 있으면 그것만. 없으면 팀 정책(사슬의 끝)부터 부모 쪽으로 각 정책 폴더의
    checks/ 와 그 상위의 checks/ 를 차례로 본다(팀 폴더가 먼저라 팀이 부모 템플릿을 같은 이름으로 덮어쓸 수 있다)."""
    if checks_dir:
        return [pathlib.Path(checks_dir)]
    out: list[pathlib.Path] = []
    for p, _ in reversed(chain):
        for c in (p.parent / "checks", p.parent.parent / "checks"):
            if c.is_dir() and c not in out:
                out.append(c)
    return out or [chain[0][0].parent.parent / "checks"]


def load_check(name: str, checks_dir) -> chk_mod.Check:
    dirs = checks_dir if isinstance(checks_dir, (list, tuple)) else [checks_dir]
    for d in dirs:
        for ext in (".yaml", ".yml"):
            p = pathlib.Path(d) / f"{name}{ext}"
            if p.is_file():
                c = chk_mod.load(p)
                if c.name != name:
                    raise pol.PolicyError(f"평가 템플릿 파일 {p.name} 의 name 이 {c.name!r} 다({name!r} 이어야 한다)")
                return c
    raise pol.PolicyError(f"평가 템플릿 {name!r} 를 {', '.join(str(d) for d in dirs)} 에서 찾지 못했다. 예제 템플릿은 `examples/team-policies/checks/` 에 있다: "
                          "필요한 파일을 팀 정책의 `checks/` 로 복사하거나 직접 만든다(파일 이름과 `name:` 이 같아야 한다)")


def resolve(path, checks_dir=None) -> tuple[dict, list[chk_mod.Check]]:
    """팀 정책 파일 -> (평평한 version 1 정책 dict, 평가 템플릿 목록). 상속이 없는 파일도 그대로 받는다(평가 템플릿만 채움).
    결과 dict 의 resolved 에 상속 사슬, 지문, 평가 템플릿 지문이 들어간다."""
    path = pathlib.Path(path)
    chain = _chain(path)
    root_path, root = chain[0]
    if root.get("version") != 1:
        raise pol.PolicyError(f"{root_path.name}: 지원하지 않는 정책 version {root.get('version')!r} (지원: 1)")
    if isinstance(root.get("rules"), dict):
        raise pol.PolicyError(f"{root_path.name}: 상속하지 않는 정책의 rules 는 규칙 목록이어야 한다")
    flat = {k: copy.deepcopy(v) for k, v in root.items() if k not in ("allow_team_observe", "checks", "inherit")}
    flat["rules"] = [copy.deepcopy(r) for r in root.get("rules") or []]
    for p, d in chain:      # 자식의 approval 이 부모 블록을 통째로 바꾸므로, 부모의 오타는 병합 전에 확인한다(#498)
        if isinstance(d.get("approval"), dict):
            pol._reject_unknown(f"{p.name}: approval ", d["approval"], pol.APPROVAL_KEYS)
    allow_observe = bool(root.get("allow_team_observe", False))
    check_names = list(root.get("checks") or [])
    for p, d in chain[1:]:
        where = p.name
        unknown = set(d) - TEAM_KEYS
        if unknown:
            raise pol.PolicyError(f"{where}: 팀 정책에 쓸 수 없는 키 {sorted(unknown)} (허용: {sorted(TEAM_KEYS)})")
        if "allow_team_observe" in d:
            raise pol.PolicyError(f"{where}: allow_team_observe 는 루트(조직 기본) 정책에서만 정한다")
        if d.get("version", 1) != 1:
            raise pol.PolicyError(f"{where}: 지원하지 않는 정책 version {d.get('version')!r}")
        changed = False
        if "rules" in d:
            ops = _rule_ops(d["rules"], where)
            flat["rules"] = _merge_rules(flat["rules"], ops, where)
            changed = any(ops.values())
        for k in SCALAR_KEYS:
            if k in d:
                flat[k] = copy.deepcopy(d[k])
                changed = changed or k in ("on_warn", "small_drop", "noise_method", "noninferiority", "budget", "require_comparable", "sample_size")
        if "mode" in d:
            if d["mode"] == "observe" and not allow_observe:
                raise pol.PolicyError(f"{where}: 루트 정책이 allow_team_observe: true 를 주지 않아 팀 정책이 observe 를 켤 수 없다(#349)")
            flat["mode"] = d["mode"]
        if "sample_size" in d and d is not root and _sample_size_loosens(root.get("sample_size"), d.get("sample_size")) \
                and any(r.get("locked") and r.get("metric") == "correctness" and "max_drop_pp" in r for r in flat["rules"]):
            raise pol.PolicyError(f"{where}: correctness 하락 규칙이 locked 라 sample_size 로 근거 부족 처리를 넓히거나 약하게 할 수 없다")
        if flat.get("require_comparable") is False and root.get("require_comparable", True) and any(r.get("locked") for r in root.get("rules") or []):
            raise pol.PolicyError(f"{where}: 고정 규칙이 있는 루트 정책의 require_comparable 은 끌 수 없다")
        for c in d.get("checks") or []:
            if c not in check_names:
                check_names.append(c)
        if "approval" in d:
            flat["approval"] = copy.deepcopy(d["approval"])
        elif changed:
            appr = dict(flat.get("approval") or {})
            if appr.get("thresholds_approved"):
                appr.update({"thresholds_approved": False, "thresholds_note": f"{d.get('name', where)} 가 기준을 바꿔 팀 승인이 필요하다"})
            flat["approval"] = appr
        flat["name"] = d.get("name", p.stem)
    cdirs = _checks_dirs(chain, checks_dir)
    loaded = [load_check(n, cdirs) for n in check_names] if check_names else []
    metrics = [c.metric for c in loaded]
    if len(set(metrics)) != len(metrics):
        raise pol.PolicyError(f"평가 템플릿 지표 이름이 겹친다: {metrics}")
    if loaded:
        flat["declared_metrics"] = {c.metric: c.declared() for c in loaded}
    seen = [r["metric"] for r in flat["rules"]]
    dup = sorted({m for m in seen if seen.count(m) > 1})
    if dup:
        raise pol.PolicyError(f"해석된 정책에 같은 지표 규칙이 두 번 있다: {dup}")
    meta = {"chain": [d.get("name", p.stem) for p, d in chain], "checks": [{"name": c.name, "metric": c.metric, "digest": c.digest} for c in loaded]}
    body = {k: v for k, v in flat.items() if k not in ("resolved",)}
    meta["digest"] = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()[:16]
    flat["resolved"] = meta
    pol.load(flat)            # 해석 결과가 유효한 version 1 정책인지 확인한다
    return flat, loaded


def load_policy(path, checks_dir=None, attachment: str | None = None) -> pol.Policy:
    """정책 파일을 읽는다. 상속·평가 템플릿이 있으면 해석한 뒤 읽는다. 기존 평평한 정책 파일은 그대로 읽힌다(하위 호환)."""
    raw = _read(pathlib.Path(path))
    if "inherit" not in raw and not raw.get("checks") and "allow_team_observe" not in raw:
        return pol.load(raw)
    flat, _ = resolve(path, checks_dir)
    if attachment:
        flat["resolved"]["attachment"] = attachment
    return pol.load(flat)


# ── 정책 연결(attachments) ──────────────────────────────────────────────────────

def _match_any(value: str | None, patterns) -> bool:
    if not patterns:
        return True
    return value is not None and any(fnmatch.fnmatchcase(value, p) for p in patterns)


def select_attachment(attachments_path, repo: str | None, branch: str | None, paths: list[str] | None = None,
                      tags: list[str] | None = None) -> dict:
    """attachments.yaml 에서 비교 대상에 맞는 연결 하나를 고른다. priority 가 가장 큰 것, 같으면 파일 순서가 앞선 것.
    맞는 것이 없으면 default: true 인 연결. 그것도 없으면 PolicyError."""
    data = _read(pathlib.Path(attachments_path))
    items = data.get("attachments")
    if not isinstance(items, list) or not items:
        raise pol.PolicyError("attachments 는 비어 있지 않은 목록이어야 한다")
    allowed = {"policy", "repos", "branches", "paths", "tags", "priority", "default", "name"}
    defaults, hits = [], []
    for i, a in enumerate(items):
        if not isinstance(a, dict) or not isinstance(a.get("policy"), str) or set(a) - allowed:
            raise pol.PolicyError(f"attachments[{i}] 는 policy(이름)와 {sorted(allowed - {'policy'})} 만 가진 매핑이어야 한다")
        for k in ("repos", "branches", "paths", "tags"):
            if k in a and (not isinstance(a[k], list) or not all(isinstance(x, str) for x in a[k])):
                raise pol.PolicyError(f"attachments[{i}].{k} 는 문자열 목록이어야 한다")
        if a.get("default"):
            defaults.append((i, a))
            if not any(k in a for k in ("repos", "branches", "paths", "tags")):
                continue
        if not (_match_any(repo, a.get("repos")) and _match_any(branch, a.get("branches"))):
            continue
        if a.get("paths") and not any(_match_any(p, a["paths"]) for p in (paths or [])):
            continue
        if a.get("tags") and not set(a["tags"]) & set(tags or []):
            continue
        hits.append((-(a.get("priority") or 0), i, a))
    if len(defaults) > 1:
        raise pol.PolicyError("default: true 인 연결이 둘 이상이다")
    if hits:
        a = sorted(hits, key=lambda x: (x[0], x[1]))[0][2]
        return {**a, "name": a.get("name") or f"{a['policy']}@{a.get('priority', 0)}", "matched": True}
    if defaults:
        a = defaults[0][1]
        return {**a, "name": a.get("name") or f"{a['policy']}(default)", "matched": False}
    raise pol.PolicyError("맞는 정책 연결이 없고 default: true 인 연결도 없다")


def load_attached(attachments_path, repo=None, branch=None, paths=None, tags=None, checks_dir=None) -> pol.Policy:
    a = select_attachment(attachments_path, repo, branch, paths, tags)
    pdir = pathlib.Path(attachments_path).parent
    return load_policy(_find(a["policy"], pdir), checks_dir, attachment=a["name"])
