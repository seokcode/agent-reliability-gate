"""arg usage — 저장된 결과 파일을 읽어 팀·에이전트·모델·기간별 토큰·비용을 합산하는 **읽기 전용** 집계(#130).

DB·네트워크를 쓰지 않는다. 입력은 `arg run` 이 만든 결과 JSON(arg-result), `arg compare` 의 비교 JSON, `arg gate --out` 의 결정 JSON.
원칙
- 가격을 모르는 비용은 0 이 아니라 '모름'이다. 합계는 `cost_status`: measured(전부 앎) / partial(일부만 앎, 값은 하한) / unknown(전혀 모름, null).
- 같은 실행(run_id + created_at)이 여러 파일에 있어도 한 번만 센다.
- 절감 추정은 **게이트 결정이 pass/warn 인 비교**만 센다. 값은 '호출당 차이'이며, 월간 금액은 사용자가 준 `monthly_calls` 가정이 있을 때만 계산하고 가정이라고 표시한다.
- 이것은 지출 관리 제품이 아니다. 팀별 영구 예산·알림·차단은 게이트웨이(#24/#48) 영역이고, 여기는 파일 기반 측정과 검사만 한다."""
from __future__ import annotations

import datetime as dt
import json
import pathlib

from .mdutil import md_cell

GROUPS = ("team", "agent", "model", "requester", "api_key")   # requester·api_key 는 API(DB)에서만 채워진다(#22, #24). 파일 결과는 '(없음)'
PERIODS = ("day", "week", "month")
NO_TEAM = "(팀 없음)"                    # 조직 집계에서 projects.team_id 가 비어 있는 프로젝트의 project_team 값
MAX_LIMIT = 1000


class UsageError(ValueError):
    pass


# ----------------------------------------------------------------------------- 읽기
def _files(paths) -> list[pathlib.Path]:
    out = []
    for p in map(pathlib.Path, paths):
        if p.is_dir():
            # `arg run --out ID` 는 확장자 없는 결과 파일을 만든다 -> .json 과 확장자 없는 파일을 함께 읽는다(.raw.json 은 원본이라 제외)
            out += sorted(x for x in p.rglob("*") if x.is_file() and x.suffix in (".json", "") and not x.name.endswith(".raw.json"))
        elif p.is_file():
            out.append(p)
        else:
            raise UsageError(f"경로가 없다: {p}")
    return out


def _parse_ts(s):
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(dt.timezone.utc)
    except ValueError:
        return None


def load(paths):
    """파일들을 분류해 (runs, comparisons, gates, skipped) 를 돌려준다. 읽을 수 없는 파일은 skipped 에 이유와 함께 남긴다."""
    runs, cmps, gates, skipped, seen = [], [], [], [], set()
    for f in _files(paths):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            skipped.append((str(f), f"읽을 수 없다: {e}"))
            continue
        if not isinstance(d, dict):
            skipped.append((str(f), "객체가 아니다"))
        elif "run" in d and "summary" in d and "cases" in d:
            r = d["run"]
            key = (r.get("run_id"), r.get("created_at"))
            if key in seen:
                continue
            seen.add(key)
            runs.append(_run_record(d, f))
        elif "comparison" in d and "head" in d and "base" in d:
            cmps.append(d)
        elif "decision" in d and "policy" in d:
            gates.append(d)
        else:
            skipped.append((str(f), "ARG 결과·비교·결정 파일이 아니다"))
    return runs, cmps, gates, skipped


def _run_record(d, f) -> dict:
    r, u, ev = d["run"], d["summary"].get("usage") or {}, d["run"].get("evaluator") or {}
    tags = r.get("tags") or {}
    n_calls = u.get("n_calls")
    if n_calls is None:                       # 예전 결과 파일: 케이스 수 x 반복 횟수로 추정
        n_calls = (r["dataset"].get("n_cases") or 0) * (r.get("repeats") or 1)
    pt, ct = u.get("total_prompt_tokens"), u.get("total_completion_tokens")
    agent_tokens = u.get("total_tokens")
    from . import judge_usage as ju    # 판정 사용량 = 메인 + 교차(정책 예산·비교 보고서와 같은 정의)
    return {"file": str(f), "run_id": r["run_id"], "ref": r["ref"], "created_at": _parse_ts(r.get("created_at")),
            "team": tags.get("team") or "(없음)", "agent": tags.get("agent") or "(없음)", "model": r["agent"]["model"],
            "requester": "(없음)", "api_key": "(없음)",
            "calls": n_calls, "prompt_tokens": pt, "completion_tokens": ct, "agent_tokens": agent_tokens,
            "judge_tokens": ju.judge_tokens(ev), "agent_cost": u.get("total_cost"),
            "judge_cost": ju.judge_cost(ev), "judge_calls": ju.judge_calls(ev)}


# ----------------------------------------------------------------------------- 집계
def _in_window(rec, since, until):
    t = rec["created_at"]
    if since is None and until is None:
        return True
    if t is None:
        return False
    return (since is None or t >= since) and (until is None or t < until)


def aggregate(runs, group_by=("team", "agent"), since=None, until=None, extra_groups=()) -> list[dict]:
    """extra_groups: API 의 팀·조직 집계가 기록에 직접 넣어 주는 묶음 키(project, project_team). CLI·프로젝트 집계에는 없다."""
    allowed = (*GROUPS, *extra_groups)
    for g in group_by:
        if g not in allowed:
            raise UsageError(f"--group 은 {allowed} 중에서 쉼표로 고른다")
    rows: dict = {}
    for r in runs:
        if not _in_window(r, since, until):
            continue
        key = tuple(r[g] for g in group_by)
        a = rows.setdefault(key, {"key": dict(zip(group_by, key)), "runs": 0, "calls": 0, "tokens_known": True,
                                  "agent_tokens": 0, "judge_tokens": 0, "judge_known": True,
                                  "cost": 0.0, "known_part": False, "cost_runs_known": 0, "cost_runs_unknown": 0})
        a["runs"] += 1
        a["calls"] += r["calls"] or 0
        if r["agent_tokens"] is None:
            a["tokens_known"] = False
        else:
            a["agent_tokens"] += r["agent_tokens"]
        if r["judge_tokens"] is None and r["judge_calls"]:
            a["judge_known"] = False                   # 판정을 했는데 토큰을 모른다
        else:
            a["judge_tokens"] += r["judge_tokens"] or 0
        if r["agent_cost"] is None or r["judge_cost"] is None:
            a["cost_runs_unknown"] += 1
            if r["agent_cost"] is not None:
                a["cost"] += r["agent_cost"]            # 아는 부분만 더한다(하한)
                a["known_part"] = True
        else:
            a["cost_runs_known"] += 1
            a["known_part"] = True
            a["cost"] += r["agent_cost"] + r["judge_cost"]
    out = []
    for a in rows.values():
        if a["cost_runs_unknown"] == 0:
            status, cost = "measured", a["cost"]
        elif not a["known_part"]:
            status, cost = "unknown", None
        else:
            status, cost = "partial", a["cost"]
        known = a["tokens_known"] and a["judge_known"]
        out.append({"key": a["key"], "runs": a["runs"], "calls": a["calls"],
                    "tokens": (a["agent_tokens"] + a["judge_tokens"]) if known else None,
                    # 묶음(예: 모델)은 에이전트 모델 기준이다: 판정 모델의 토큰은 judge_tokens 로 따로 보인다
                    "agent_tokens": a["agent_tokens"] if a["tokens_known"] else None, "judge_tokens": a["judge_tokens"] if a["judge_known"] else None,
                    "cost_usd": cost, "cost_status": status, "cost_unknown_runs": a["cost_runs_unknown"]})
    out.sort(key=lambda x: tuple(x["key"].values()))
    return out


def savings(cmps, gates, monthly_calls=None) -> list[dict]:
    """게이트가 pass/warn 이었던 비교에서 '호출당' 토큰·비용 차이를 모은다. 결정 파일이 없는 비교는 세지 않는다(통과 여부를 모름)."""
    dec = {}
    for g in gates:
        c = g.get("compared") or {}
        if c.get("head_run_id"):
            dec[(c.get("base_run_id"), c["head_run_id"])] = g["decision"]
    out = []
    for c in cmps:
        bid, hid = c["base"]["run_id"], c["head"]["run_id"]
        d = dec.get((bid, hid))
        if d not in ("pass", "warn"):
            continue
        by = {m["name"]: m for m in c["head"]["metrics"]}
        byb = {m["name"]: m for m in c["base"]["metrics"]}
        t_h, t_b = (by.get("tokens") or {}).get("mean"), (byb.get("tokens") or {}).get("mean")
        c_h, c_b = (by.get("cost") or {}).get("mean"), (byb.get("cost") or {}).get("mean")
        tags = c["head"].get("tags") or {}
        row = {"base": bid, "head": hid, "decision": d, "team": tags.get("team") or "(없음)", "agent": tags.get("agent") or "(없음)",
               "tokens_per_call_delta": (t_h - t_b) if t_h is not None and t_b is not None else None,
               "cost_per_call_delta": (c_h - c_b) if c_h is not None and c_b is not None else None}
        if monthly_calls:
            row["assumed_monthly_calls"] = monthly_calls
            row["monthly_tokens_delta"] = row["tokens_per_call_delta"] * monthly_calls if row["tokens_per_call_delta"] is not None else None
            row["monthly_cost_delta"] = row["cost_per_call_delta"] * monthly_calls if row["cost_per_call_delta"] is not None else None
        out.append(row)
    return out


# ----------------------------------------------------------------------------- 예산 검사
def period_window(period: str, now: dt.datetime):
    now = now.astimezone(dt.timezone.utc)
    if period == "day":
        s = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return s, s + dt.timedelta(days=1)
    if period == "week":
        s = (now - dt.timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
        return s, s + dt.timedelta(days=7)
    if period == "month":
        s = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        e = (s.replace(year=s.year + 1, month=1) if s.month == 12 else s.replace(month=s.month + 1))
        return s, e
    raise UsageError(f"period 는 {PERIODS} 중 하나")


def load_budgets(path) -> list[dict]:
    import yaml
    try:
        data = yaml.safe_load(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        raise UsageError(f"예산 파일을 읽을 수 없다: {e}") from None
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("budgets"), list) or not data["budgets"]:
        raise UsageError("예산 파일은 {version: 1, budgets: [ ... ]} 형식이어야 한다")
    out = []
    for i, b in enumerate(data["budgets"]):
        if not isinstance(b, dict):
            raise UsageError(f"budgets[{i}] 는 매핑이어야 한다")
        extra = set(b) - {"name", "team", "agent", "model", "period", "max_cost_usd", "max_tokens"}
        if extra:
            raise UsageError(f"budgets[{i}] 에 알 수 없는 키: {sorted(extra)}")
        if not isinstance(b.get("name"), str) or not b["name"]:
            raise UsageError(f"budgets[{i}].name 이 필요하다")
        if b.get("period") not in PERIODS:
            raise UsageError(f"budgets[{i}].period 는 {PERIODS} 중 하나")
        if "max_cost_usd" not in b and "max_tokens" not in b:
            raise UsageError(f"budgets[{i}] 에는 max_cost_usd 또는 max_tokens 가 필요하다")
        for k in ("max_cost_usd", "max_tokens"):
            if k in b and (isinstance(b[k], bool) or not isinstance(b[k], (int, float)) or b[k] <= 0):
                raise UsageError(f"budgets[{i}].{k} 는 0 보다 큰 숫자")
        out.append(b)
    return out


def check_budgets(runs, budgets, now) -> list[dict]:
    """예산마다 현재 기간(UTC)의 사용량을 비교한다. 상태: ok / exceeded / unknown(상한이 있는 값을 알 수 없음)."""
    res = []
    for b in budgets:
        s, e = period_window(b["period"], now)
        sel = [r for r in runs if _in_window(r, s, e)
               and all(b.get(k) in (None, r[k]) for k in ("team", "agent", "model"))]
        tok_known = all(r["agent_tokens"] is not None and r["judge_tokens"] is not None for r in sel)
        tokens = sum((r["agent_tokens"] or 0) + (r["judge_tokens"] or 0) for r in sel)
        cost_unknown = [r for r in sel if r["agent_cost"] is None or r["judge_cost"] is None]
        cost = sum((r["agent_cost"] or 0.0) + (r["judge_cost"] or 0.0) for r in sel if r not in cost_unknown)
        status, reasons = "ok", []
        if "max_tokens" in b:
            if tokens > b["max_tokens"]:
                status = "exceeded"; reasons.append(f"토큰 {tokens:,} > {b['max_tokens']:,}")
            elif not tok_known:
                status = "unknown" if status == "ok" else status; reasons.append("일부 실행의 토큰을 몰라 상한을 확인할 수 없다")
        if "max_cost_usd" in b:
            if cost > b["max_cost_usd"]:
                status = "exceeded"; reasons.append(f"비용 ${cost:.6f} > ${b['max_cost_usd']:g}")
            elif cost_unknown:
                status = "unknown" if status == "ok" else status
                reasons.append(f"비용을 모르는 실행 {len(cost_unknown)}건(가격 미등록) — 아는 부분 합 ${cost:.6f} 는 하한이다")
        res.append({"name": b["name"], "period": b["period"], "window": [s.isoformat(), e.isoformat()], "runs": len(sel),
                    "tokens": tokens, "cost_usd_known_part": cost, "status": status, "reasons": reasons})
    return res


# ----------------------------------------------------------------------------- 표
def _fmt_cost(r):
    if r["cost_usd"] is None:
        return "모름"
    return f"${r['cost_usd']:.6f}" + (" (하한)" if r["cost_status"] == "partial" else "")


def table(rows, group_by) -> str:
    L = ["| " + " | ".join(group_by) + " | 실행 | 호출 | 토큰 | 비용 |", "|" + "---|" * (len(group_by) + 4)]
    for r in rows:
        L.append("| " + " | ".join(md_cell(r["key"][g]) for g in group_by) + f" | {r['runs']} | {r['calls']:,} | "
                 + (f"{r['tokens']:,}" if r["tokens"] is not None else "모름") + f" | {_fmt_cost(r)} |")
    if any(r["cost_status"] != "measured" for r in rows):
        L += ["", "_비용이 '모름' 또는 '(하한)'인 행은 가격이 등록되지 않은 모델의 실행이 섞여 있다. 0원이 아니다._"]
    return "\n".join(L)


# ----------------------------------------------------------------------------- 공개 이름(API 가 저장된 결과 요약에서 같은 집계를 낸다)
def run_record(doc: dict, source: str = "db") -> dict:
    """결과 문서(또는 DB 에 저장된 요약)에서 집계용 기록 하나를 만든다. 형식이 맞지 않으면 KeyError/TypeError."""
    return _run_record(doc, source)


parse_iso = _parse_ts


def parse_window(since, until):
    """since/until 문자열을 (시각, 시각) 으로. 형식이 틀리면 UsageError."""
    t_since, t_until = parse_iso(since) if since else None, parse_iso(until) if until else None
    if (since and t_since is None) or (until and t_until is None):
        raise UsageError("since/until 은 ISO 날짜(예: 2026-11-01)")
    return t_since, t_until


def parse_groups(group: str, default: tuple) -> tuple:
    return tuple(g for g in group.split(",") if g) or default


def clamp_limit(limit: int) -> int:
    return max(1, min(limit, MAX_LIMIT))


def records_from_runs(runs, extra=None) -> tuple[list[dict], int]:
    """성공한 실행 행들에서 집계용 기록을 만든다. 읽을 수 없는 요약은 건너뛰고 개수를 센다. extra(run) 가 기록에 값을 더한다.
    프로젝트·팀·조직 집계가 같은 변환과 집계(`aggregate`)를 쓰도록 한 곳에 둔다."""
    out, skipped = [], 0
    for r in runs:
        try:
            out.append({**run_record(r.result_summary, f"run:{r.id}"), "requester": r.requested_by or "(없음)",
                        "api_key": str(r.api_key_id) if r.api_key_id else "(키 아님)", **(extra(r) if extra else {})})
        except (KeyError, TypeError, AttributeError):
            skipped += 1
    return out, skipped
