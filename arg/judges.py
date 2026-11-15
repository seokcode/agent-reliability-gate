"""판정 모델 구성(메인 + 고위험 교차 판정). 순수 함수만 있고 네트워크 호출이 없다.

- 메인 판정: 모든 케이스의 Evidence(근거 인용)를 채점한다. 기본 solar-pro4.
- 교차 판정: 고위험 라벨(기본 permission_denied, missing_secret_or_config) 케이스만 다른 모델로 한 번 더 채점한다. 기본 solar-mini4.
  (OpenAI 크레딧 소진으로 gpt-6-luna 대신 저비용 Upstage 모델을 기본으로 둔다. 메인과 같은 제공사라 독립성은 약하다 —
  제공사가 다른 gpt-6-luna·claude-haiku-5-5 가 대안이다. TODO: 교차 판정 '역할'의 검증은 reports/12_solar-mini4_후보_검증.md 결과로 연결한다.)
  메인과 교차의 성공 여부가 갈리면 사람 검토로 보낸다(router.decide 의 cross_disagree).
- 오픈소스라 사용자가 쓰는 제공사를 알 수 없다. 같은 제공사로 골라도 막지 않고 경고만 한다.
- '검증됨' 등급이 아니라 "우리가 이 정도 검증했다"는 요약 문구만 보여 준다(VALIDATION_NOTES)."""
from __future__ import annotations

DEFAULT_MAIN = "solar-pro4"
DEFAULT_CROSS = "solar-mini4"
DEFAULT_CROSS_LABELS = ("permission_denied", "missing_secret_or_config")   # router.HIGH_RISK 와 같은 값
NONE_VALUES = (None, "", "none")
CROSS_ROLE_UNVALIDATED = ("solar-mini4",)   # 분류 정확도만 측정했고 '교차 판정 역할'로는 아직 검증하지 않은 모델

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
    lines += ["", f"  ※ {VALIDATION_CAVEAT}"]
    if res.get("notes"):
        lines += ["", "안내:"] + [f"  - {x}" for x in res["notes"]]
    if res["warnings"]:
        lines += ["", "경고:"] + [f"  - {x}" for x in res["warnings"]]
    return "\n".join(lines)
