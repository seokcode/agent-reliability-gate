"""PR 코멘트 본문(코멘트 1개를 갱신한다). 로그 원문 대신 마스킹된 근거 몇 줄만 싣는다."""
from __future__ import annotations

from .client import MARKER

MAX_EVIDENCE_CHARS = 400


def _clip(s: str) -> str:
    s = (s or "").strip().replace("`", "'")
    return s[:MAX_EVIDENCE_CHARS] + ("…" if len(s) > MAX_EVIDENCE_CHARS else "")


def build(results: list[dict], dashboard_url: str | None = None, warnings: list[str] | None = None, skipped_reason: str | None = None) -> str:
    """results: [{job_name, status, label, evidence, human_review_needed, cross_reasons, same_provider}]."""
    lines = [MARKER, "## ARG: CI 실패 원인 분류", ""]
    if skipped_reason:
        lines += [f"분류하지 않았다: {skipped_reason}", ""]
    for r in results:
        if r["status"] == "model_check_failed":
            lines.append(f"- **{r['job_name']}**: 모델 검증 실패로 분류하지 않음 — {r.get('evidence', '')}")
            continue
        lab = f"`{r['label']}`" if r.get("label") else "라벨을 읽지 못함"
        mark = " (사람 검토 필요)" if r.get("human_review_needed") else ""
        lines.append(f"- **{r['job_name']}**: {lab}{mark}")
        if r.get("evidence"):
            lines.append(f"  - 근거: `{_clip(r['evidence'])}`")
        if r.get("cross_label") and r["cross_label"] != r.get("main_label"):
            lines.append(f"  - 교차 모델은 `{r['cross_label']}` 로 판정해 갈렸다")
        if r.get("same_provider"):
            lines.append("  - 주의: 메인과 교차 모델이 같은 제공사라 독립성이 약하다")
    pend = sum(1 for r in results if r.get("human_review_needed"))
    if pend:
        lines += ["", f"사람 검토 대기 {pend}건"]
    for w in warnings or []:
        lines += ["", f"경고: {w}"]
    if dashboard_url:
        lines += ["", f"[대시보드에서 보기]({dashboard_url})"]
    lines += ["", "<sub>ARG 는 이 PR 의 코드를 실행하지 않고 실패 로그만 읽었다. 로그의 비밀값처럼 보이는 문자열은 가렸다.</sub>"]
    return "\n".join(lines) + "\n"
