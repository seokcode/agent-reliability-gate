"""정책 임계값 도구: 점검(check), 보정 제안(calibrate), 사람의 승인 기록(approve). 모델 호출 없음, 표준 라이브러리 + PyYAML.

- check    정책 파일을 읽어 형식·범위 오류를 이유와 함께 보여 준다. 정책 파일은 사용자가 직접 고쳐도 되고, 고친 뒤 이 명령으로 확인한다.
- calibrate 사용자가 가진 비교 결과(arg compare 의 JSON, 케이스별 정오 포함)로 small_drop 임계값 후보를 **제안**한다.
            파일을 자동으로 덮어쓰지 않는다. `--write` 를 줄 때만 입력과 다른 경로에 사본 YAML 을 쓰고, 승인 표시는 항상 '미승인'으로 둔다.
- approve  사람이 "이 임계값(과 데이터셋)을 검토하고 승인한다"는 사실을 정책 파일의 approval 칸에 기록한다. `--by`·`--evidence` 가 필수이고
            `--yes` 를 줘야만 파일을 쓴다(없으면 바뀔 내용만 보여 준다). 이 모듈은 어떤 경우에도 스스로 승인하지 않는다.

보정의 원리(쉬운 말)
1. "실제 퇴행"의 기준을 정한다: 사용자가 준 목록(--truth) 또는 기본 정의 — 케이스 단위 짝지은 부트스트랩 신뢰구간 상한이 0 미만이고 하락이 material_pp(기본 3%p) 이상.
2. 케이스를 보정용/검증용 절반으로 나눈다(같은 데이터로 맞추고 같은 데이터로 평가하면 과적합이라서). 절반은 --groups 로 묶음(예: 저장소) 단위로 나눌 수 있다.
3. 후보 임계값 격자를 보정용 절반에서 평가해 하나를 고르고, 검증용 절반에서 현재 값과 비교해 보여 준다.
고르는 기준(순서대로): 퇴행 아닌 변경을 fail 로 막은 건수 0 → 퇴행을 warn 이상으로 알린 비율 최대 → fail 로 막은 비율 최대 → 현재 값과 가까운 것.
"""
from __future__ import annotations

import copy
import hashlib
import itertools
import json
import pathlib
import re
from datetime import datetime, timezone

import yaml

from . import policy as pol
from . import smalldrop

GRID = {
    "max_drop_pp": [2.0, 3.0, 5.0],
    "confidence": [0.8, 0.9, 0.95, 0.99],
    "always_fail_drop_pp": [5.0, 7.5, 10.0, 15.0],
    "min_label_cases": [5, 10, 15],
}
QUALITY_ONLY = ("correctness", "correctness_macro")


# ---------------------------------------------------------------- check
def check(path) -> tuple[bool, str]:
    """정책 파일 검증. (통과 여부, 사람이 읽을 메시지)."""
    try:
        p = pol.load(path)
    except pol.PolicyError as e:
        return False, f"정책 오류: {e}"
    except (OSError, yaml.YAMLError) as e:
        return False, f"정책 파일을 읽을 수 없다: {e}"
    sd = p.small_drop
    msg = [f"정책 `{p.name}` v{p.version}: 규칙 {len(p.rules)}개, 임계값 승인 {'완료' if p.thresholds_approved else '전(not_ready)'}"]
    if sd.get("enabled"):
        msg.append(f"small_drop 켜짐: 신뢰수준 {sd['confidence']}, 최소 케이스 {sd['min_cases']}, 최소 라벨 케이스 {sd['min_label_cases']}, 무조건 fail 하락 {sd['always_fail_drop_pp']:g}%p")
    else:
        msg.append("small_drop 꺼짐(흔들림 범위 밖 하락은 모두 규칙 심각도 그대로)")
    ss = p.sample_size
    if ss:
        msg.append(f"sample_size 켜짐: 나빠진 케이스 {ss['min_worse_cases']}건 미만인 correctness 하락은 근거 부족 -> {ss['on_inconclusive']}")
    return True, "\n".join(msg)


# ---------------------------------------------------------------- 입력 다루기
def _name(res: dict, fallback: str) -> str:
    return str((res.get("head") or {}).get("run_id") or fallback)


def _pairs(res, ids=None):
    out = []
    for d in res.get("cases_diff") or []:
        if d.get("base_correct_rate") is None or d.get("head_correct_rate") is None:
            continue
        if ids is not None and d["case_id"] not in ids:
            continue
        out.append((d["case_id"], d["base_correct_rate"], d["head_correct_rate"], d.get("category")))
    return out


def _macro_change(pairs) -> float | None:
    per: dict = {}
    for _, b, h, c in pairs:
        if c:
            per.setdefault(c, []).append(h - b)
    return 100.0 * sum(sum(v) / len(v) for v in per.values()) / len(per) if per else None


def subset_result(res: dict, ids) -> dict:
    """비교 결과를 케이스 부분집합 기준으로 다시 만든다(요약 지표·cases_diff 를 부분집합에서 재계산).
    흔들림 범위(within_noise)는 반복 측정에서 나온 값이라 부분집합에서 다시 구할 수 없어 False(= 규칙 심사 대상)로 둔다."""
    pairs = _pairs(res, ids)
    out = copy.deepcopy(res)
    out["cases_diff"] = [d for d in (res.get("cases_diff") or []) if d["case_id"] in ids]
    n = len(pairs)
    delta = []
    for row in (res.get("comparison") or {}).get("delta", []):
        row = dict(row)
        if row.get("name") == "correctness" and n:
            row.update(base=sum(b for _, b, _, _ in pairs) / n, head=sum(h for _, _, h, _ in pairs) / n,
                       change=100.0 * sum(h - b for _, b, h, _ in pairs) / n, within_noise=False)
        elif row.get("name") == "correctness_macro":
            mc = _macro_change(pairs)
            if mc is not None:
                row.update(change=mc, within_noise=False)
        delta.append(row)
    out["comparison"] = dict(res["comparison"], delta=delta)
    return out


def stat_truth(res: dict, material_pp=3.0, confidence=0.95, resamples=2000, seed=11) -> bool:
    """기본 '실제 퇴행' 정의: 짝지은 부트스트랩 신뢰구간 상한 < 0 이고 평균 하락이 material_pp 이상."""
    pairs = _pairs(res)
    if not pairs:
        return False
    diffs = [h - b for _, b, h, _ in pairs]
    _, hi = smalldrop.paired_ci(diffs, confidence, resamples, seed)
    return hi < 0 and -100.0 * sum(diffs) / len(diffs) >= material_pp


# ---------------------------------------------------------------- 후보 평가
def candidate_policy(base_raw: dict, params: dict) -> pol.Policy:
    """후보 임계값을 입힌 정책(품질 규칙만, 시뮬레이션용으로 승인 완료 상태). 실제 파일에는 쓰지 않는다."""
    raw = copy.deepcopy(base_raw)
    rules = [r for r in raw.get("rules", []) if r.get("metric") in QUALITY_ONLY and "max_drop_pp" in r]
    for r in rules:
        if r["metric"] == "correctness":
            r["max_drop_pp"] = float(params["max_drop_pp"])
    if not rules:
        rules = [{"metric": "correctness", "max_drop_pp": float(params["max_drop_pp"])}]
    raw["rules"] = rules
    sd = dict(raw.get("small_drop") or {})
    sd.update(enabled=True, confidence=params["confidence"], always_fail_drop_pp=params["always_fail_drop_pp"], min_label_cases=params["min_label_cases"])
    raw["small_drop"] = sd
    raw["approval"] = {"dataset_digest": "SIM", "thresholds_approved": True}
    raw["require_comparable"] = False
    return pol.load(raw)


def _decision(res: dict, policy: pol.Policy) -> str:
    r = copy.deepcopy(res)
    r.setdefault("head", {}).setdefault("dataset", {})["digest"] = "SIM"
    return pol.decide(r, policy)["decision"]


def evaluate(results: dict[str, dict], truth: dict[str, bool], base_raw: dict, params: dict) -> dict:
    """results: 이름 → 비교 결과. truth: 이름 → 실제 퇴행 여부. 후보 params 의 판정과 혼동 집계."""
    policy = candidate_policy(base_raw, params)
    dec = {n: _decision(r, policy) for n, r in results.items()}
    pos = [n for n in results if truth[n]]
    neg = [n for n in results if not truth[n]]
    c = dict(
        tp_fail=sum(dec[n] == "fail" for n in pos), tp_warn=sum(dec[n] == "warn" for n in pos), fn_pass=sum(dec[n] == "pass" for n in pos),
        fp_fail=sum(dec[n] == "fail" for n in neg), fp_warn=sum(dec[n] == "warn" for n in neg), tn_pass=sum(dec[n] == "pass" for n in neg),
        n_pos=len(pos), n_neg=len(neg))
    c["recall_alert"] = (c["tp_fail"] + c["tp_warn"]) / len(pos) if pos else None
    c["recall_fail"] = c["tp_fail"] / len(pos) if pos else None
    c["decisions"] = dec
    return c


def _distance(params: dict, current: dict) -> float:
    d = 0.0
    for k, vals in GRID.items():
        span = (max(vals) - min(vals)) or 1.0
        d += abs(params[k] - current[k]) / span
    return d


def _score_key(c: dict, params: dict, current: dict):
    return (c["fp_fail"], -(c["recall_alert"] or 0.0), -(c["recall_fail"] or 0.0), _distance(params, current))


def current_params(base_raw: dict) -> dict:
    sd = smalldrop.normalize(base_raw.get("small_drop"))
    th = next((r["max_drop_pp"] for r in base_raw.get("rules", []) if r.get("metric") == "correctness" and "max_drop_pp" in r), 3.0)
    return dict(max_drop_pp=float(th), confidence=sd["confidence"], always_fail_drop_pp=sd["always_fail_drop_pp"], min_label_cases=sd["min_label_cases"])


def split_ids(ids, groups: dict | None = None) -> tuple[set, set]:
    """보정용/검증용 절반. 묶음(예: 저장소)이 주어지면 묶음 단위로 나눠 같은 묶음이 양쪽에 걸치지 않게 한다. 해시 기반이라 결정적."""
    a, b = set(), set()
    for i in sorted(ids):
        key = (groups or {}).get(i, i)
        (a if int(hashlib.sha1(str(key).encode()).hexdigest(), 16) % 2 == 0 else b).add(i)
    return a, b


def calibrate(results: dict[str, dict], base_raw: dict, truth: dict[str, bool] | None = None, groups: dict | None = None,
              material_pp: float = 3.0, grid: dict | None = None) -> dict:
    """보정 제안. 반환: 제안 params, 보정용/검증용/전체 평가(현재 값 vs 제안 값), 경고."""
    grid = grid or GRID
    notes: list[str] = []
    if len(results) < 4:
        notes.append(f"비교 결과가 {len(results)}개뿐이라 보정이 불안정하다(권장: 퇴행 있는 변경과 없는 변경을 합쳐 10개 이상)")
    all_ids = sorted({d["case_id"] for r in results.values() for d in (r.get("cases_diff") or [])})
    if len(all_ids) < 60:
        notes.append(f"케이스가 {len(all_ids)}건뿐이라 절반으로 나누면 신뢰구간이 매우 넓다")
    cal_ids, val_ids = split_ids(all_ids, groups)

    def truths(ids):
        if truth is not None:
            return {n: bool(truth[n]) for n in results}
        return {n: stat_truth(subset_result(r, ids), material_pp) for n, r in results.items()}

    cal = {n: subset_result(r, cal_ids) for n, r in results.items()}
    val = {n: subset_result(r, val_ids) for n, r in results.items()}
    t_cal, t_val = truths(cal_ids), truths(val_ids)
    if not any(t_cal.values()) or all(t_cal.values()):
        notes.append("보정용 절반에서 '실제 퇴행'이 전부 있거나 전부 없어 보정이 무의미하다(퇴행 있는 변경과 없는 변경이 모두 필요)")
    cur = current_params(base_raw)
    keys = list(grid)
    best, best_key, evaluated = None, None, 0
    for vals in itertools.product(*(grid[k] for k in keys)):
        params = dict(zip(keys, vals))
        c = evaluate(cal, t_cal, base_raw, params)
        evaluated += 1
        key = _score_key(c, params, cur)
        if best_key is None or key < best_key:
            best, best_key = params, key
    strip = lambda c: {k: v for k, v in c.items() if k != "decisions"}   # noqa: E731
    out = dict(
        current=cur, proposed=best, evaluated_candidates=evaluated, notes=notes,
        split=dict(calibration_cases=len(cal_ids), validation_cases=len(val_ids), grouped=bool(groups), truth="사용자 제공" if truth is not None else f"기본 정의(신뢰구간 상한<0 & 하락≥{material_pp:g}%p)"),
        calibration=dict(current=strip(evaluate(cal, t_cal, base_raw, cur)), proposed=strip(evaluate(cal, t_cal, base_raw, best)), truth=t_cal),
        validation=dict(current=strip(evaluate(val, t_val, base_raw, cur)), proposed=strip(evaluate(val, t_val, base_raw, best)), truth=t_val),
    )
    full_truth = truth if truth is not None else {n: stat_truth(r, material_pp) for n, r in results.items()}
    out["full"] = dict(current=evaluate(results, full_truth, base_raw, cur), proposed=evaluate(results, full_truth, base_raw, best), truth=full_truth)
    return out


def render(rep: dict) -> str:
    def row(c):
        f = lambda v: "-" if v is None else f"{v*100:.0f}%"   # noqa: E731
        return (f"fail로 잡음 {c['tp_fail']} / warn으로 알림 {c['tp_warn']} / 놓침(pass) {c['fn_pass']} (실제 퇴행 {c['n_pos']}건) · "
                f"퇴행 아닌데 fail {c['fp_fail']} / warn {c['fp_warn']} / pass {c['tn_pass']} (비퇴행 {c['n_neg']}건) · 알림 재현율 {f(c['recall_alert'])}, fail 재현율 {f(c['recall_fail'])}")
    L = ["== 임계값 보정 제안(제안만 한다. 파일은 --write 를 줘야 사본으로 저장되고, 승인은 `arg policy approve` 로 사람이 한다) ==",
         f"실제 퇴행의 기준: {rep['split']['truth']}",
         f"케이스 분할: 보정용 {rep['split']['calibration_cases']}건 / 검증용 {rep['split']['validation_cases']}건" + (" (묶음 단위)" if rep["split"]["grouped"] else " (케이스 해시 단위)"),
         f"현재 값: {json.dumps(rep['current'], ensure_ascii=False)}", f"제안 값: {json.dumps(rep['proposed'], ensure_ascii=False)}  (후보 {rep['evaluated_candidates']}개 평가)", ""]
    for key, title in (("calibration", "보정용 절반(여기서 골랐으므로 낙관적)"), ("validation", "검증용 절반(고르는 데 쓰지 않음, 이쪽이 더 믿을 만함)"), ("full", "전체")):
        L += [f"[{title}]", "  현재: " + row(rep[key]["current"]), "  제안: " + row(rep[key]["proposed"])]
    if rep["notes"]:
        L += ["", "주의:"] + [f"- {n}" for n in rep["notes"]]
    L += ["", "한계: 같은 데이터로 고른 값이므로 새 데이터에서 다시 확인해야 한다. 신뢰구간 계산은 반복 측정이 아니라 케이스 단위 표본 흔들림만 본다."]
    return "\n".join(L)


def write_copy(src, dst, params: dict, rep_note: str = "") -> pathlib.Path:
    """제안 값을 정책 사본(dst)에 쓴다. dst 는 src 와 달라야 하고, 승인 표시는 미승인으로 되돌린다."""
    src, dst = pathlib.Path(src), pathlib.Path(dst)
    if dst.resolve() == src.resolve():
        raise pol.PolicyError("--write 경로가 입력 정책 파일과 같다. 사본 경로를 지정하라(원본은 자동으로 덮어쓰지 않는다)")
    raw = yaml.safe_load(src.read_text(encoding="utf-8"))
    for r in raw.get("rules", []):
        if r.get("metric") == "correctness" and "max_drop_pp" in r:
            r["max_drop_pp"] = params["max_drop_pp"]
    sd = dict(raw.get("small_drop") or {})
    sd.update(enabled=True, confidence=params["confidence"], always_fail_drop_pp=params["always_fail_drop_pp"], min_label_cases=params["min_label_cases"])
    raw["small_drop"] = sd
    ap = dict(raw.get("approval") or {})
    ap.update(thresholds_approved=False, thresholds_approved_by=None, thresholds_approved_at=None)
    raw["approval"] = ap
    pol.load(raw)    # 쓰기 전에 검증
    header = "# `arg policy calibrate` 가 제안한 사본이다. 임계값은 제안일 뿐이고 승인 전(thresholds_approved: false)이다.\n# 검토 후 `arg policy approve` 로 사람이 승인해야 release 게이트로 쓸 수 있다.\n" + (f"# {rep_note}\n" if rep_note else "")
    dst.write_text(header + yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return dst


# ---------------------------------------------------------------- approve
_APPROVAL_KEYS = ("dataset_digest", "dataset_approved_by", "dataset_approved_at", "thresholds_approved", "thresholds_approved_by", "thresholds_approved_at", "evidence_ref")


def approve(path, by: str, evidence: str, thresholds: bool = False, dataset_digest: str | None = None, yes: bool = False) -> tuple[dict, str]:
    """approval 칸을 갱신한다. yes 가 아니면 쓰지 않고 바뀔 내용만 돌려준다. (바뀐 칸 dict, 설명). 주석은 보존한다(줄 단위 편집)."""
    if not by or not by.strip():
        raise pol.PolicyError("--by(승인하는 사람 이름)는 필수다")
    if not evidence or not evidence.strip():
        raise pol.PolicyError("--evidence(검토 근거: 보고서·PR 링크)는 필수다")
    if not thresholds and not dataset_digest:
        raise pol.PolicyError("승인할 대상이 없다: --thresholds 또는 --dataset-digest 를 하나 이상 지정하라")
    path = pathlib.Path(path)
    from . import policy_resolve as prs
    flat, _ = prs.resolve(path)       # 승인하려는 파일이 유효한지 먼저 확인(inherit·평가 템플릿 지표가 있는 정책도 풀어서 검사한다)
    pol.load(flat)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    changes: dict = {"evidence_ref": evidence.strip()}
    if thresholds:
        changes.update(thresholds_approved="true", thresholds_approved_by=by.strip(), thresholds_approved_at=now)
    if dataset_digest:
        changes.update(dataset_digest=dataset_digest.strip(), dataset_approved_by=by.strip(), dataset_approved_at=now)
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    start = next((i for i, l in enumerate(lines) if re.match(r"^approval:\s*(#.*)?$", l)), None)
    if start is None:
        raise pol.PolicyError("정책 파일에 approval: 블록이 없다")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].strip() and not lines[i].startswith((" ", "\t", "#"))), len(lines))
    seen = set()
    drop = set()
    for i in range(start + 1, end):
        m = re.match(r"^(\s+)(\w+):", lines[i])
        if m and m.group(2) in changes:
            v = changes[m.group(2)]
            val = v if v in ("true", "false") else json.dumps(v, ensure_ascii=False)
            lines[i] = f"{m.group(1)}{m.group(2)}: {val}   # arg policy approve\n"
            seen.add(m.group(2))
            # 값이 여러 줄로 접힌 칸(긴 문자열을 yaml.safe_dump 가 줄바꿈해 쓴 경우)은 이어지는 들여쓴 줄도 같이 지운다.
            # 지우지 않으면 새 값 뒤에 옛 값의 나머지 줄이 남아 YAML 이 깨진다.
            indent = len(m.group(1))
            j = i + 1
            while j < end and lines[j].strip() and not lines[j].lstrip().startswith("#") and len(lines[j]) - len(lines[j].lstrip()) > indent:
                drop.add(j)
                j += 1
    lines = [l for k, l in enumerate(lines) if k not in drop]
    missing = set(changes) - seen
    if missing:       # 칸이 없으면 approval: 바로 아래에 더한다(처음 승인하는 팀이 칸을 직접 만들지 않아도 된다)
        if re.match(r"^approval:\s*\{\s*\}\s*(#.*)?$", lines[start]) or re.match(r"^approval:\s*\S", lines[start]) and not lines[start].strip().endswith(":"):
            raise pol.PolicyError("approval: 는 한 줄 값이 아니라 들여쓴 블록이어야 한다")
        for k in sorted(missing):
            v = changes[k]
            val = v if v in ("true", "false") else json.dumps(v, ensure_ascii=False)
            lines.insert(start + 1, f"  {k}: {val}   # arg policy approve\n")
    new_text = "".join(lines)
    doc = yaml.safe_load(new_text)        # 결과가 올바른 YAML 이고 approval 이 매핑인지 확인(평가 템플릿·상속은 시작할 때 이미 풀어 검사했다)
    if not isinstance(doc.get("approval"), dict) or not all(k in doc["approval"] for k in changes):
        raise pol.PolicyError("승인 기록 결과가 올바르지 않다(approval 블록 형식을 확인하라)")
    if yes:
        path.write_text(new_text, encoding="utf-8")
    return changes, ("기록함" if yes else "미리보기(--yes 를 주면 파일에 기록)")
