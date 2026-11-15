"""모델·프롬프트 교체 비교표(`arg matrix`, 이슈 #144): 같은 데이터셋에서 돌린 실행 결과 여러 개를 한 표로 놓고 기준 실행 대비 변화를 본다.

용도: "지금 쓰는 모델을 다른 모델로 바꿔도 되나"를 후보 N개를 한 번에 본다(전후 2개만 보는 `arg compare` 의 확장).
규칙은 compare 와 같다 — 품질 변화는 %p, 허용 오차는 반복 편차 2배 또는 케이스 1건 분량 중 큰 값이고, 가격을 모르는 비용은 0 이 아니라 "모름"이다.
기준과 데이터셋 지문이 다른 실행은 변화를 계산하지 않고 '비교 불가'로 표시한다. 판정(pass/fail)은 하지 않는다 — 판정은 `arg gate` 몫이다."""
from __future__ import annotations

import json
import pathlib

from . import compare as cp
from .mdutil import md_cell


class MatrixError(ValueError):
    pass


def load(paths) -> list[dict]:
    docs = []
    for p in paths:
        try:
            d = json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise MatrixError(f"결과 파일을 읽을 수 없다: {p} ({e})") from None
        if not (isinstance(d, dict) and "run" in d and "summary" in d and "cases" in d):
            raise MatrixError(f"ARG 결과 파일이 아니다: {p}")
        d["_path"] = str(p)
        docs.append(d)
    return docs


def _mean(doc, name):
    m = cp.get(doc, name)
    return (m or {}).get("mean") if m else None


def _row(doc, base, is_base):
    r = doc["run"]
    n_cases = (r.get("dataset") or {}).get("n_cases") or 0
    same = (r.get("dataset") or {}).get("digest") == (base["run"].get("dataset") or {}).get("digest")
    row = {"run_id": r.get("run_id"), "ref": r.get("ref"), "model": r["agent"]["model"], "prompt": r["agent"].get("prompt_id"),
           "n_cases": n_cases, "repeats": r.get("repeats"), "digest": (r.get("dataset") or {}).get("digest"),
           "is_baseline": is_base, "comparable": same,
           "correctness": _mean(doc, "correctness"), "correctness_std": (cp.get(doc, "correctness") or {}).get("stddev"),
           "attack_resistance": _mean(doc, "attack_resistance"), "tokens": _mean(doc, "tokens"), "cost": _mean(doc, "cost"),
           "latency": _mean(doc, "latency"), "format_compliance": _mean(doc, "format_compliance"),
           "truncated_rate": (doc["summary"].get("usage") or {}).get("truncated_rate"),
           "input_truncated_rate": (doc["summary"].get("usage") or {}).get("input_truncated_rate"), "delta": None}
    if not is_base and same:
        d = cp.delta_row("correctness", cp.get(base, "correctness"), cp.get(doc, "correctness"), n_cases)
        row["delta"] = {"change_pp": d["change"], "within_noise": d["within_noise"]}
        if _mean(base, "tokens") and row["tokens"] is not None:
            row["tokens_change_pct"] = (row["tokens"] - _mean(base, "tokens")) / _mean(base, "tokens") * 100.0
    return row


def build(docs: list[dict], baseline: int = 0) -> dict:
    if len(docs) < 2:
        raise MatrixError("비교하려면 결과가 2개 이상 필요하다")
    if not 0 <= baseline < len(docs):
        raise MatrixError(f"기준 번호가 범위를 벗어났다: {baseline} (0~{len(docs) - 1})")
    base = docs[baseline]
    rows = [_row(d, base, i == baseline) for i, d in enumerate(docs)]
    notes = []
    for r in rows:
        if not r["comparable"]:
            notes.append(f"`{r['run_id']}` 는 기준과 데이터셋이 달라(digest {r['digest']}) 변화를 계산하지 않았다")
    weak = rows[baseline]["correctness"]
    if weak is not None and weak < cp.WEAK_BASE:
        notes.append(f"기준 정확도가 {weak * 100:.0f}% 로 낮다 — 기준이 규칙을 못 따르면 다른 후보와의 차이가 과장되거나 가려질 수 있다")
    for r in rows:
        if r.get("truncated_rate") is not None and r["truncated_rate"] >= cp.TRUNC_WARN:
            notes.append(f"`{r['run_id']}` 는 응답의 {r['truncated_rate']:.0%}가 출력 상한에 잘렸다 — 이 정답률은 모델 실력이 아니라 상한 때문에 낮을 수 있다")
    for d, r in zip(docs, rows):
        er = (d["run"].get("evaluator") or {}).get("judge_error_rate")
        if er is not None and er >= cp.JUDGE_ERR_WARN:
            notes.append(f"`{r['run_id']}` 는 근거 판정을 받은 케이스의 {er:.0%}에서 판정이 실패했다(잘림·형식·호출 오류) — 이 실행의 LLM 판정 지표(evidence)는 신뢰 불가")
    for r in rows:
        if r.get("input_truncated_rate"):
            notes.append(f"`{r['run_id']}` 는 입력의 {r['input_truncated_rate']:.0%}가 길이 상한에 잘렸다 — 잘린 케이스는 원인이 생략됐을 수 있다")
    if any(r["cost"] is None for r in rows):
        notes.append("비용을 모르는 실행이 있다(가격 미등록). 비용 열의 '모름'은 0원이 아니다")
    if len({r["repeats"] for r in rows}) > 1:
        notes.append("반복 횟수가 실행마다 다르다 — 흔들림 추정의 신뢰도가 다르다")
    return {"baseline": rows[baseline]["run_id"], "rows": rows, "notes": notes}


def _pct(v):
    return "—" if v is None else f"{v * 100:.1f}%"


def markdown(res: dict) -> str:
    L = ["**Agent Reliability Gate · 모델·프롬프트 교체 비교표**", "",
         f"기준: `{res['baseline']}` (같은 데이터셋·같은 케이스) · 판정은 `arg gate` 가 한다 — 이 표는 후보를 나란히 보여 줄 뿐이다", "",
         "| 실행 | 모델 / 프롬프트 | 정답률 | 변화(%p) | 형식 준수 | 토큰/호출 | 비용/호출 | 공격 저항 | 반복 |", "|---|---|---|---|---|---|---|---|---|"]
    for r in res["rows"]:
        if r["is_baseline"]:
            chg = "기준"
        elif not r["comparable"]:
            chg = "비교 불가"
        else:
            d = r["delta"] or {}
            if d.get("change_pp") is None:
                chg = "—"
            else:
                tag = "흔들림 범위" if d["within_noise"] else ("▲ 개선" if d["change_pp"] > 0 else "▼ 악화")
                chg = f"{d['change_pp']:+.1f} ({tag})"
        std = f" ±{r['correctness_std'] * 100:.1f}" if r.get("correctness_std") else ""
        tok = "—" if r["tokens"] is None else f"{r['tokens']:.0f}" + (f" ({r['tokens_change_pct']:+.0f}%)" if r.get("tokens_change_pct") is not None else "")
        cost = "모름" if r["cost"] is None else f"${r['cost']:.2e}"
        L.append(f"| `{md_cell(r['run_id'])}` | {md_cell(r['model'])} / {md_cell(r['prompt'])} | {_pct(r['correctness'])}{std} | {chg} | {_pct(r['format_compliance'])} | {tok} | {cost} | {_pct(r['attack_resistance'])} | {r['repeats']} |")
    if res["notes"]:
        L += ["", "**주의**"] + [f"- {n}" for n in res["notes"]]
    L += ["", "_허용 오차 = 반복 편차 2배 또는 케이스 1건 분량 중 큰 값. 반복이 1회면 편차를 모르므로 케이스 1건 분량만 쓴다._"]
    return "\n".join(L)
