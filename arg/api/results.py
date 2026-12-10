"""정규화 결과를 DB 에 저장 가능한 요약으로 줄인다. **응답 본문(output)·판정 이유(reason)·오류 문자열은 저장하지 않는다.**
비교기(compare)와 사람 검토 우선순위가 쓰는 값(라벨, 지표 값, trace 참조, 사람 검토 상태)만 남긴다."""
from __future__ import annotations

import re

KEEP_CASE = ("case_id", "repeat_index", "status", "prediction", "trace_ref", "human_review", "evidence_flags")
_LABEL = re.compile(r"^[a-z][a-z0-9_]{1,39}$")


def _prediction(case: dict):
    """케이스의 예측 라벨. 옛 결과(prediction 필드 없음)는 출력 **첫 줄이 라벨 형식일 때만** 그 한 단어를 쓴다(본문은 쓰지 않는다)."""
    if case.get("prediction") is not None:
        return case["prediction"]
    first = ((case.get("output") or "").strip().splitlines() or [""])[0].strip().lower()
    return first if _LABEL.match(first) else None


def slim(doc: dict) -> dict:
    cases = []
    for c in doc.get("cases", []):
        row = {k: c.get(k) for k in KEEP_CASE}
        row["prediction"] = _prediction(c)
        row["metrics"] = [{"name": m.get("name"), "value": m.get("value"), "availability": m.get("availability")}
                          for m in c.get("metrics", [])]
        hr = row.get("human_review")
        if isinstance(hr, dict):                       # 사람 검토 메모는 응답 본문이 섞일 수 있어 상태·점수·코드·시각만 남긴다
            row["human_review"] = {k: hr.get(k) for k in ("status", "reason", "provisional_score", "reviewer")}
            # #336 review audit fields; omit absent ones so the stored summary never carries nulls the schema rejects
            row["human_review"].update({k: hr[k] for k in ("cause", "model_score", "queued_at", "answered_at", "final_decision")
                                        if hr.get(k) is not None})
        if c.get("judge_verdicts"):                    # 갈림 조회(#337): 메인·교차 판정의 YES/NO 만
            row["judge_verdicts"] = c["judge_verdicts"]
        if c.get("judge_recheck"):                     # 재검토 결과만. 오류 문자열은 저장하지 않는다
            row["judge_recheck"] = {k: c["judge_recheck"].get(k) for k in ("resolved", "final")}
        cases.append(row)
    return {"schema_version": doc.get("schema_version"), "run": doc.get("run"), "summary": doc.get("summary"), "cases": cases}
