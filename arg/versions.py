"""모델·프롬프트 버전 기록(결과 JSON 의 기록 형식과 읽는 쪽 도우미).

기록하는 것(추정으로 채우지 않는다. 응답에 없으면 비워 두고 '모름'으로 표시한다):
- 요청한 이름: 에이전트 `run.agent.model`, 판정 `run.evaluator.judge_model`, 교차 판정 `run.evaluator.judge_cross_model`.
- 제공사·게이트웨이가 응답에 돌려준 값: 응답 본문의 `model`(response_models, 값별 호출 수 response_model_counts, 없던 호출 수 response_model_missing_calls),
  LiteLLM 응답 헤더 `x-litellm-model-name`(게이트웨이 설정의 상위 모델 이름), `x-litellm-model-id`(게이트웨이 배포 식별자), `x-litellm-version`.
- version_status: snapshot(응답 식별자 중 요청한 이름과 다른 것이 있다 = 제공사가 별칭 뒤의 식별자를 알려 줌) /
  alias_only(응답 식별자가 모두 요청한 이름과 같다 = 제공사가 실제 버전을 알려 주지 않음) / unknown(이 실행에서 응답 식별자를 하나도 못 받음).
  기록 필드가 아예 없는 예전 결과는 summarize() 가 no_record 로 표시한다.
- 프롬프트: prompt_id(= name@vN 또는 파일 이름), prompt_name, prompt_version(정수 또는 null), prompt_source(registry/file/builtin), prompt_digest.

2026-11-16 실확인(LiteLLM 1.104.0 경유 Upstage solar-mini4, 호출 2회): 응답 `model` 은 별칭 `solar-mini4` 그대로였고(alias_only),
`x-litellm-model-name` 은 `openai/solar-mini4`, `x-litellm-model-id` 는 64자 해시, `x-litellm-version` 은 `1.104.0`, `system_fingerprint` 는 null 이었다.
즉 이 제공사는 별칭 뒤의 날짜·스냅샷 식별자를 돌려주지 않으므로, 그 변화는 이 기록으로 감지할 수 없고 게이트웨이 설정 변화만 감지된다."""
from __future__ import annotations

import re

GW_FIELDS = (("gateway_model_name", "gateway_model_names"), ("gateway_model_id", "gateway_model_ids"), ("gateway_version", "gateway_versions"))
STATUS_LABEL = {"snapshot": "제공사 식별자 확인", "alias_only": "별칭만 확인(제공사가 실제 버전을 알려 주지 않음)",
                "unknown": "응답 식별자 없음", "no_record": "기록 없음"}
_REF = re.compile(r"^(?P<name>.+)@v(?P<ver>[1-9][0-9]*)$")


def prompt_digest(text: str) -> str:
    """프롬프트 내용 해시(sha256 앞 16자). 줄바꿈 표기(CRLF/LF) 차이로 다른 프롬프트로 보이지 않게 정규화한다.
    API 계층이 arg.runner 를 import 할 수 없어(tests/test_import_boundary.py) 이 모듈에 둔다. runner.prompt_digest 는 같은 함수다."""
    import hashlib
    norm = text.replace(chr(13) + chr(10), chr(10))
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def split_ref(ref: str) -> tuple[str, int | None]:
    """`name@v3` -> ('name', 3). 버전 표기가 없으면 (ref, None)."""
    m = _REF.match(ref or "")
    return (m.group("name"), int(m.group("ver"))) if m else (ref or "", None)


def observe_usage(u: dict, r: dict) -> None:
    """모델 호출 결과 r 하나를 누적기 u 에 반영한다(동시 호출이면 호출하는 쪽이 락을 잡는다)."""
    rm = r.get("response_model")
    if rm:
        c = u.setdefault("response_model_counts", {})
        c[rm] = c.get(rm, 0) + 1
    else:
        u["response_model_missing"] = u.get("response_model_missing", 0) + 1
    for src, dst in GW_FIELDS:
        v = r.get(src)
        if v and v not in u.setdefault(dst, []):
            u[dst].append(v)


def from_calls(calls: list) -> dict:
    u: dict = {}
    for c in calls:
        observe_usage(u, c)
    return u


def status_of(requested: str | None, response_models) -> str:
    rms = [m for m in (response_models or []) if m]
    if not rms:
        return "unknown"
    return "snapshot" if any(m != requested for m in rms) else "alias_only"


def fields(u: dict, requested: str | None, prefix: str) -> dict:
    """누적기 -> 결과 JSON 필드. prefix: 에이전트 '', 판정 'judge_', 교차 판정 'judge_cross_'. 관측이 하나도 없으면 빈 dict(필드를 만들지 않는다)."""
    if not u or not (u.get("response_model_counts") or u.get("response_model_missing") or u.get("gateway_model_names")):
        return {}
    counts = dict(sorted((u.get("response_model_counts") or {}).items()))
    out = {f"{prefix}response_models": sorted(counts),
           f"{prefix}response_model_counts": counts,
           f"{prefix}response_model_missing_calls": int(u.get("response_model_missing", 0)),
           f"{prefix}version_status": status_of(requested, list(counts))}
    for _, dst in GW_FIELDS:
        if u.get(dst):
            out[f"{prefix}{dst}"] = sorted(u[dst])
    return out


def mixed(values) -> bool:
    """한 실행 안에서 서로 다른 식별자가 관측됐나."""
    return len([v for v in (values or []) if v]) > 1


def _role(requested, doc_part: dict, prefix: str) -> dict | None:
    if requested is None:
        return None
    g = lambda k: doc_part.get(f"{prefix}{k}")
    st = g("version_status")
    has = any(g(k) is not None for k in ("response_models", "gateway_model_names", "gateway_model_ids", "gateway_versions"))
    return {"requested": requested, "response_models": g("response_models") or [], "response_model_counts": g("response_model_counts") or {},
            "response_model_missing_calls": g("response_model_missing_calls"),
            "gateway_model_names": g("gateway_model_names") or [], "gateway_model_ids": g("gateway_model_ids") or [],
            "gateway_versions": g("gateway_versions") or [],
            "status": st if (st and has) else "no_record",
            "mixed": mixed(g("response_models")) or mixed(g("gateway_model_names"))}


def summarize(doc: dict) -> dict:
    """결과 JSON 한 개 -> 화면·API·리포트가 쓰는 버전 요약. 기록이 없는 예전 결과도 받는다(status=no_record)."""
    run = (doc or {}).get("run") or {}
    ag, ev = run.get("agent") or {}, run.get("evaluator") or {}
    pid = ag.get("prompt_id")
    name, ver = split_ref(pid) if pid else (None, None)
    prompt = {"id": pid, "name": ag.get("prompt_name") or name,
              "version": ag["prompt_version"] if "prompt_version" in ag else ver,
              "source": ag.get("prompt_source"), "digest": ag.get("prompt_digest")}
    return {"agent": _role(ag.get("model"), ag, ""),
            "judge": _role(ev.get("judge_model"), ev, "judge_"),
            "cross": _role(ev.get("judge_cross_model"), ev, "judge_cross_"),
            "prompt": prompt if pid else None,
            "judge_prompt": ({"digest": ev.get("judge_prompt_digest"), "recommended": ev.get("judge_prompt_recommended")}
                             if ev.get("judge_prompt_digest") else None)}


def line(role: dict | None, label: str) -> str:
    """사람이 읽는 한 줄. 기록이 없으면 '기록 없음'."""
    if not role:
        return f"{label}: 해당 없음"
    st = STATUS_LABEL.get(role["status"], role["status"])
    parts = [f"요청 `{role['requested']}`"]
    if role["response_models"]:
        parts.append("응답 식별자 " + ", ".join(f"`{m}`×{role['response_model_counts'].get(m, '?')}" for m in role["response_models"]))
    if role["gateway_model_names"]:
        parts.append("게이트웨이 모델 " + ", ".join(f"`{m}`" for m in role["gateway_model_names"]))
    if role["gateway_versions"]:
        parts.append("게이트웨이 " + ", ".join(role["gateway_versions"]))
    miss = role.get("response_model_missing_calls")
    if miss:
        parts.append(f"식별자 없는 호출 {miss}건")
    if role["mixed"]:
        parts.append("**한 실행에서 서로 다른 식별자가 관측됨**")
    return f"{label}: " + " · ".join(parts) + f" ({st})"


def prompt_line(p: dict | None) -> str:
    if not p:
        return "프롬프트: 기록 없음"
    ver = f"v{p['version']}" if p.get("version") else "버전 정보 없음"
    src = {"registry": "저장소", "file": "파일", "builtin": "내장 템플릿"}.get(p.get("source") or "", "출처 기록 없음")
    dg = f", 지문 {p['digest']}" if p.get("digest") else ""
    return f"프롬프트 `{p['name'] or p['id']}` ({ver}, {src}{dg})"
