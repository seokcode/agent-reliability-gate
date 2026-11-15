"""판정 모델 구성(메인 + 고위험 교차 판정). 순수 함수만 있고 네트워크 호출이 없다.

- 메인 판정: 모든 케이스의 Evidence(근거 인용)를 채점한다. 기본 solar-pro4.
- 교차 판정: 고위험 라벨(기본 permission_denied, missing_secret_or_config) 케이스만 다른 모델로 한 번 더 채점한다. 기본 gpt-6-luna(OpenAI).
  (2026-11-15 사용자 결정. 근거: reports/20_gpt-6-luna_교차판정_검증.md — 최종 정답 final2 기준 고위험 615쌍에서 luna 가 mini4·haiku 보다
  오판 포착률·갈림 정밀도·독립성이 높았다. OpenAI 키(게이트웨이)가 없으면 교차 판정만 건너뛰고 안내한다. 키가 없는 사용자는
  --cross-judge solar-mini4 로 바꿀 수 있으나 같은 제공사라 독립성이 약하다.)
  메인과 교차의 성공 여부가 갈리면 한 번 재검토(서로의 판정·이유를 보여 주는 조정 라운드)하고, 그래도 갈리면 사람 검토로 보낸다
  (router.decide 의 cross_disagree 는 '재검토 후에도 갈림'을 뜻한다. 재검토를 끄면 갈리자마자 사람 검토).
- 오픈소스라 사용자가 쓰는 제공사를 알 수 없다. 같은 제공사로 골라도 막지 않고 경고만 한다.
- '검증됨' 등급이 아니라 "우리가 이 정도 검증했다"는 요약 문구만 보여 준다(VALIDATION_NOTES)."""
from __future__ import annotations

DEFAULT_MAIN = "solar-pro4"
DEFAULT_CROSS = "gpt-6-luna"
DEFAULT_CROSS_LABELS = ("permission_denied", "missing_secret_or_config")   # router.HIGH_RISK 와 같은 값
NONE_VALUES = (None, "", "none")
CROSS_ROLE_UNVALIDATED = ()   # '교차 판정 역할'을 아직 검증하지 않은 모델(2026-11-15 보고서 20 으로 luna·mini4·haiku 모두 측정해 비었다)
# '교차 판정 역할'의 측정(reports/20_gpt-6-luna_교차판정_검증.md): 최종 정답 final2(지문 b662e7362df3b6b8), 고위험 615쌍, 메인 solar-pro4, 호출 1회.
CROSS_ROLE_BASIS = ("고위험 615쌍, 정답 세트 final2(지문 b662e7362df3b6b8; 정답 일부는 모델 판정), 메인 solar-pro4 와의 비교, 호출 1회 — 참고용")
CROSS_ROLE_NOTES = {
    "gpt-6-luna": "교차 판정 역할: 오판 포착률 49.3%, 갈림 정밀도 44.2%, 갈림 비율 26.8%, 메인과 함께 틀리는 비율 38.2%, 호출 1,000회당 약 $0.064 "
                  "(에이전트가 틀렸는데 메인과 함께 YES 14.2%로 놓침은 mini4 보다 많다)",
    "solar-mini4": "교차 판정 역할: 오판 포착률 33.8%, 갈림 정밀도 19.7%, 갈림 비율 41.3%, 메인과 함께 틀리는 비율 69.4%(같은 제공사라 독립성 약함), "
                   "호출 1,000회당 약 $0.042",
    "claude-haiku-5-5": "교차 판정 역할: 오판 포착률 36.5%, 갈림 정밀도 18.1%, 갈림 비율 48.6%, 메인과 함께 틀리는 비율 64.0%, 호출 1,000회당 약 $0.123"
                        "(상한 설정에 따라 형식 오류가 날 수 있다)",
}

_PREFIX_PROVIDER = (("solar-", "upstage"), ("syn-", "upstage"), ("gpt-", "openai"), ("o1", "openai"), ("o3", "openai"),
                    ("claude-", "anthropic"), ("gemini-", "google"), ("gemma", "google"))

VALIDATION_CAVEAT = ("원인 분류 정확도 기준이며 판정(근거 인용 YES/NO) 자체를 검증한 것이 아니다. 정답 세트가 작아(어려운 경계 33건, 고위험 64건) "
                     "참고용이다. 공개 OSS CI 로그 3천여 건, 2026-11 자체 검증.")

VALIDATION_NOTES = {
    "solar-pro4": "어려운 경계 33건 정확도 78.8%, 형식 성공 100%, 같은 질문 반복 시 답 일치 약 97%, 호출 1,000회당 약 $0.51",
    "gpt-6-luna": "어려운 경계 33건 정확도 75.8%, 형식 성공 100%, 반복 일치 약 94%, 호출 1,000회당 약 $0.60",
    "claude-haiku-5-5": "어려운 경계 33건 정확도 78.8%, 형식 성공 약 87%(응답 약 13%에서 라벨 추출 실패), 반복 일치 약 95%, 호출 1,000회당 약 $0.46",
    "solar-mini4": "어려운 경계 33건 정확도 66.7%, 형식 성공 100%, 반복 일치 약 96%, 호출 1,000회당 약 $0.15",
    "gpt-5.4-nano": "어려운 경계 33건 정확도 63.6%, 형식 성공 99.9%, 반복 일치 약 91%, 호출 1,000회당 약 $0.69",
    "gpt-5-nano": "어려운 경계 33건 정확도 21.2%, 형식 성공 98.8%, 반복 일치 약 84%(정확도·일관성 최하), 호출 1,000회당 약 $0.18",
}


def is_off(model) -> bool:
    return model in NONE_VALUES or (isinstance(model, str) and model.strip().lower() == "none")


def provider_of(model) -> str:
    """모델 이름 접두어로 제공사를 추정한다. 모르면 'unknown'(LiteLLM 별칭은 사용자가 정하므로 추정일 뿐이다)."""
    if not model:
        return "unknown"
    m = str(model).lower().split("/")[-1]
    for pre, prov in _PREFIX_PROVIDER:
        if m.startswith(pre):
            return prov
    return "unknown"


def validation_note(model) -> str | None:
    return VALIDATION_NOTES.get(model)


def cross_role_note(model) -> str | None:
    """교차 판정 '역할'로 측정한 요약(없으면 None)."""
    return CROSS_ROLE_NOTES.get(model)


def unavailable_notice(cross) -> str:
    """교차 판정을 쓸 수 없어(키 없음·게이트웨이에 모델 없음·호출 실패) 건너뛸 때 실행 중 한 번만 보여 줄 안내."""
    if cross == DEFAULT_CROSS:
        return (f"[판정 모델 안내] 기본 교차 판정 {cross} 를 쓸 수 없어 이번 실행에서는 교차 판정을 건너뜁니다. "
                f"OpenAI 키(게이트웨이)를 설정하거나 --cross-judge solar-mini4 (같은 제공사라 독립성이 약함)로 바꿀 수 있습니다. "
                "건너뛴 사실은 결과 JSON evaluator.cross_status 에 기록됩니다.")
    return (f"[판정 모델 안내] 교차 판정 {cross} 를 쓸 수 없어 이번 실행에서는 교차 판정을 건너뜁니다. "
            "게이트웨이의 키·모델 등록을 확인하거나 --cross-judge 로 다른 모델을 고르세요(결과 JSON evaluator.cross_status 에 기록됩니다).")


def parse_labels(value) -> tuple[str, ...]:
    """쉼표 문자열 또는 반복 가능한 값에서 고위험 라벨 튜플을 만든다. 비어 있으면 기본값."""
    if value is None:
        return DEFAULT_CROSS_LABELS
    items = value.split(",") if isinstance(value, str) else list(value)
    out = tuple(x.strip() for x in items if x and x.strip())
    return out or DEFAULT_CROSS_LABELS


def same_provider(main, cross) -> bool:
    """메인·교차가 같은 제공사로 추정되는가(둘 다 켜져 있고 제공사를 알 때)."""
    if is_off(main) or is_off(cross):
        return False
    pm, pc = provider_of(main), provider_of(cross)
    return pm == pc and pm != "unknown"


def is_default_pair(main, cross) -> bool:
    return main == DEFAULT_MAIN and cross == DEFAULT_CROSS


def notes(main, cross) -> list[str]:
    """기본 구성이라 알고 쓰는 것에 대한 안내(경고 아님). 기본 구성이 같은 제공사라는 사실을 한 번만 알려 준다."""
    if is_default_pair(main, cross) and same_provider(main, cross):
        return [f"기본 구성의 메인({main})과 교차({cross})는 같은 제공사({provider_of(main)})다: 독립성은 약하다. "
                "제공사가 다른 모델(gpt-6-luna, claude-haiku-5-5 등)을 --cross-judge 로 고르면 독립성이 올라간다."]
    return []


def warnings(main, cross) -> list[str]:
    """메인·교차 구성에 대한 경고 목록. 예외를 던지지 않고 실행도 막지 않는다."""
    w = []
    if is_off(main):
        w.append("메인 판정이 꺼져 있다(--judge none): Evidence 점수 없이 규칙 지표만 낸다.")
    if is_off(cross):
        return w
    if is_off(main):
        return w
    if main == cross:
        w.append(f"메인과 교차 판정 모델이 같다({main}): 교차 판정의 의미가 없다.")
    elif same_provider(main, cross) and not is_default_pair(main, cross):
        w.append(f"메인과 교차 판정이 같은 제공사({provider_of(main)})다: 같은 회사 모델끼리는 서로 편들 수 있어 교차 판정이 약해진다.")
    for role, m in (("메인", main), ("교차", cross)):
        if m and not validation_note(m):
            w.append(f"{role} 판정 모델 {m!r}: 검증 이력 없음(우리가 측정한 모델이 아니다). 작은 정답 세트로 먼저 확인해 보길 권한다.")
    return w


def resolve(main=None, cross=None, cross_labels=None) -> dict:
    """None 은 기본값으로 채운다. 'none' 은 그 판정을 끈다."""
    m = DEFAULT_MAIN if main is None else main
    c = DEFAULT_CROSS if cross is None else cross
    labels = parse_labels(cross_labels)
    return {"main": m, "cross": c, "cross_labels": list(labels),
            "main_provider": provider_of(m), "cross_provider": provider_of(c),
            "same_provider": same_provider(m, c),
            "warnings": warnings(m, c), "notes": notes(m, c)}


# ------------------------------------------------------------------------------------ 갈림 재검토(조정 라운드)
# 사용자 결정(2026-11-15): 메인과 교차 판정이 갈리면 한 번 더 검토하고, 재검토 후에도 갈리면 사람 검토로 보낸다.
# (원 문장 "여전히 같다면 사람 검토"는 "재검토 후에도 의견이 같아지지 않으면"으로 해석했다.)
# 온도 0 에서 같은 질문을 다시 하면 같은 답이 나오므로 의미가 없다. 그래서 '서로의 판정과 이유를 보여 주고 다시 판단하게 하는' 조정 라운드를 쓴다.
# 재검토는 1회뿐이다(무한 루프 금지). 호출 실패·형식 오류는 '일치하지 않음'으로 보아 사람 검토로 보낸다(보수적).
import re as _re

RECHECK_REASON_MAX = 400
_VERDICT_RX = _re.compile(r"VERDICT\s*[:：]\s*(YES|NO)\b", _re.I)


def verdict_word(ok) -> str:
    return "YES" if ok else "NO"


def recheck_prompt(criteria: str, log: str, output: str, own_ok, own_reason, other_ok, other_reason, res=None) -> str:
    """조정 라운드 질문(순수 함수). 상대 의견에 동조하지 말고 로그에 실제로 있는 줄만 근거로 삼으라고 명시한다.
    문구는 공개 템플릿 `arg/prompts/templates/judge_recheck.txt` 에 있다(docs/prompts.md). `res` 는 사용자가 구획을 덮어쓴 `prompts.Resolved` 이고,
    없으면 권장본이다(기본 렌더 결과는 예전 하드코딩 문자열과 바이트 단위로 같다 — tests/test_prompts.py)."""
    from . import prompts as _p
    return _p.recheck_text(res or _p.resolve("judge-recheck"), criteria, log, output, own_ok, own_reason, other_ok, other_reason, RECHECK_REASON_MAX)


def parse_verdict(text):
    """재검토 응답에서 YES/NO 를 읽는다. 못 읽으면 None."""
    if not text:
        return None
    m = _VERDICT_RX.search(text)
    if m:
        return m.group(1).upper() == "YES"
    first = text.strip().split()
    if first and first[0].strip(".:,*").upper() in ("YES", "NO"):
        return first[0].strip(".:,*").upper() == "YES"
    return None


def recheck_call(gen_main, gen_cross, criteria, log, output, main_ok, main_reason, cross_ok, cross_reason, prompt_res=None) -> dict:
    """갈린 호출 하나를 1회 재검토한다. gen_main/gen_cross: 프롬프트(str) -> 응답 텍스트. 둘 중 하나라도 실패하면 resolved=False."""
    res = {"triggered": True, "main_initial": bool(main_ok), "cross_initial": bool(cross_ok),
           "main_final": None, "cross_final": None, "resolved": False, "final": None, "error": None}
    try:
        res["main_final"] = parse_verdict(gen_main(recheck_prompt(criteria, log, output, main_ok, main_reason, cross_ok, cross_reason, prompt_res)))
        res["cross_final"] = parse_verdict(gen_cross(recheck_prompt(criteria, log, output, cross_ok, cross_reason, main_ok, main_reason, prompt_res)))
    except Exception as e:     # 잔액 부족·시간 초과 등: 재검토만 포기하고 사람 검토로 보낸다
        res["error"] = f"{type(e).__name__}: {str(e)[:120]}"
    if res["main_final"] is None or res["cross_final"] is None:
        res["error"] = res["error"] or "재검토 응답에서 YES/NO 를 읽지 못했다"
    elif res["main_final"] == res["cross_final"]:
        res["resolved"], res["final"] = True, res["main_final"]
    return res


def recheck_summary(calls) -> dict:
    """재검토 집계(결과 JSON evaluator 용). calls: runner 호출 목록."""
    rc = [c["judge_recheck"] for c in calls if c.get("judge_recheck")]
    return {"triggered": len(rc), "resolved": sum(1 for r in rc if r.get("resolved")),
            "persisted": sum(1 for r in rc if not r.get("resolved"))}


def cross_targets(calls, labels) -> list[int]:
    """교차 판정할 호출의 인덱스: 기대 정답 category 또는 예측 label 이 고위험인 호출."""
    hr = set(labels)
    return [i for i, c in enumerate(calls) if (c.get("category") in hr) or (c.get("label") in hr)]


def render(res: dict) -> str:
    lines = ["판정 모델 구성", f"  메인 판정: {res['main']} (제공사 추정: {res['main_provider']})",
             f"  교차 판정: {res['cross']} (제공사 추정: {res['cross_provider']})" if not is_off(res["cross"]) else "  교차 판정: 꺼짐",
             f"  교차 판정 대상 라벨: {', '.join(res['cross_labels'])}", ""]
    for role, m in (("메인", res["main"]), ("교차", res["cross"])):
        if is_off(m):
            continue
        n = validation_note(m)
        extra = " (교차 판정 역할로는 아직 검증 전)" if role == "교차" and m in CROSS_ROLE_UNVALIDATED else ""
        lines.append(f"  [{role}] {m}: " + (n if n else "검증 이력 없음") + extra)
        rn = cross_role_note(m) if role == "교차" else None
        if rn:
            lines.append(f"      {rn}")
    lines += ["", f"  ※ {VALIDATION_CAVEAT}"]
    if not is_off(res["cross"]) and cross_role_note(res["cross"]):
        lines.append(f"  ※ 교차 판정 역할 측정 기준: {CROSS_ROLE_BASIS}")
    if res.get("notes"):
        lines += ["", "안내:"] + [f"  - {x}" for x in res["notes"]]
    if res["warnings"]:
        lines += ["", "경고:"] + [f"  - {x}" for x in res["warnings"]]
    return "\n".join(lines)
