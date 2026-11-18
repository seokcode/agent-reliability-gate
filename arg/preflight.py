"""모델 사전 검증(계획서 8-1, D-31 범위): 요청을 본격적으로 보내기 전에, 고른 모델로 실제로 나가는지 1회 확인한다.

순서(모델마다):
1. 키가 있는가 (`arg.setup_cmd.key_status` 와 같은 기준: 값은 읽지 않고 있는지만 본다)
2. 게이트웨이 `/v1/models` 목록에 그 모델이 있는가 (`arg.setup_cmd.check_gateway`)
3. 짧은 시험 호출 1회(출력 토큰 작게)로 응답 `model` 식별자를 받아 요청 이름과 비교한다

판정:
- `match`        응답 식별자가 요청 이름이거나, 요청 이름 뒤에 버전·날짜가 붙은 형태(예: solar-pro4-260806)
- `alias_only`   응답 식별자가 없거나 요청 이름 그대로라 실제 버전은 모른다. **경고만 하고 진행한다**(D-11)
- `mismatch`     요청과 다른 모델이 응답했다고 제공사·게이트웨이가 알려 줌 -> 멈춤
- `unavailable`  키 없음, 연결 실패, 목록에 없음, 인증 실패, 시험 호출 실패 -> 멈춤

재사용(D-13): (키를 담은 환경 변수 이름, 게이트웨이 주소, 역할, 모델) 조합으로 결과를 저장해 두고 시간 제한(`ARG_PREFLIGHT_TTL_S`,
기본 3600초) 안에서는 시험 호출 없이 쓴다. 키 값·키 해시는 저장하지 않는다.

한계: 제공사가 별칭만 돌려주면(`alias_only`) 실제 버전은 알 수 없다. 이 검증은 '요청과 다른 모델이 응답했다고 알려 준 경우'만 잡는다.
식별자는 제공사·게이트웨이가 보내는 값이라 그쪽이 바꿔 쓰면 알 수 없다. `unconfirmed`(식별자 형식을 판단 불가)는 D-31 로 만들지 않았고
형식이 다르면 `mismatch` 로 멈춘다(D-12: 실제 식별자를 보고 정할 때까지 보수적으로).
"""
from __future__ import annotations

import os
import re
import time
from typing import Callable

from . import common as ac
from . import judges

STOP = {"mismatch", "unavailable"}
DEFAULT_TTL_S = 3600.0
_CACHE: dict[tuple, tuple[float, dict]] = {}


class PreflightError(RuntimeError):
    """사전 검증이 멈춤 판정을 냈다. `report` 에 역할별 결과가 있다."""

    def __init__(self, report: dict):
        self.report = report
        super().__init__(render_stop(report))


def ttl_s() -> float:
    try:
        return float(ac.cfg("ARG_PREFLIGHT_TTL_S", DEFAULT_TTL_S))
    except (TypeError, ValueError):
        return DEFAULT_TTL_S


def enabled() -> bool:
    return str(ac.cfg("ARG_PREFLIGHT", "on")).lower() not in ("off", "0", "false", "no")


def _strip_provider(name: str) -> str:
    return name.split("/", 1)[1] if "/" in name else name


def classify_identity(requested: str, response_model: str | None) -> str:
    """응답 식별자와 요청 이름의 관계. 'alias_only' | 'match' | 'mismatch'."""
    if not response_model:
        return "alias_only"
    got, want = _strip_provider(response_model), _strip_provider(requested)
    if got == want:
        return "alias_only"
    # 요청 이름 뒤에 구분자와 숫자가 든 접미사(날짜·버전)가 붙은 경우만 같은 모델의 스냅샷으로 본다
    if re.fullmatch(re.escape(want) + r"[-@:_.]\d[\w.-]*", got):
        return "match"
    return "mismatch"


def _result(role: str, model: str, status: str, **extra) -> dict:
    return {"role": role, "model": model, "status": status, "checked_at": time.time(), **extra}


def verify_model(role: str, model: str, *, key: str | None = None, key_env: str = "ARG_GATEWAY_KEY", url: str | None = None,
                 call: Callable | None = None, listing: Callable | None = None, now: Callable[[], float] = time.time,
                 use_cache: bool = True) -> dict:
    """모델 하나를 검증해 결과 dict 를 돌려준다(예외로 죽지 않는다). 키 값은 결과에 넣지 않는다."""
    from . import setup_cmd
    if judges.is_off(model):
        return _result(role, model, "match", note="꺼짐(검증 대상 아님)")
    url = (url if url is not None else ac.gateway_url() or "").rstrip("/")
    key = key if key is not None else (os.environ.get(key_env) or ac.cfg(key_env, "") or "")
    ck = (key_env, url, role, model)
    hit = _CACHE.get(ck) if use_cache else None
    if hit and now() - hit[0] < ttl_s():
        return {**hit[1], "cached": True}
    base = {"key_env": key_env, "gateway": url}
    if not url:
        return _result(role, model, "unavailable", reason="게이트웨이 주소가 없다(ARG_GATEWAY_URL)", **base)
    if not key:
        return _result(role, model, "unavailable", reason=f"키가 없다({key_env})", **base)
    lst = (listing or setup_cmd.check_gateway)(url, key, [model])
    if not lst.get("reachable"):
        return _result(role, model, "unavailable", reason="게이트웨이에 연결하지 못했다: " + "; ".join(lst.get("errors", [])[:2]), **base)
    if lst.get("models_listed") is None:
        return _result(role, model, "unavailable", reason="모델 목록을 읽지 못했다: " + "; ".join(lst.get("errors", [])[:2]), **base)
    if lst.get("missing_models"):
        return _result(role, model, "unavailable", reason=f"키로 쓸 수 있는 모델 목록에 `{model}` 이 없다", **base)
    try:
        r = (call or ac.call_llm)(model, "ping", temperature=0.0, max_tokens=16)
    except Exception as e:      # 호출 실패는 원인만 남긴다(응답 본문에 키는 없다)
        return _result(role, model, "unavailable", reason=f"시험 호출 실패: {type(e).__name__}: {str(e)[:160]}", **base)
    resp = r.get("response_model")
    status = classify_identity(model, resp)
    res = _result(role, model, status, response_model=resp, gateway_model_name=r.get("gateway_model_name"),
                  gateway_model_id=r.get("gateway_model_id"), **base)
    if status == "mismatch":
        res["reason"] = f"요청 `{model}` 인데 응답 식별자가 `{resp}` 이다"
    elif status == "alias_only":
        res["warning"] = "응답 식별자가 별칭이라 실제 버전은 확인할 수 없다(경고만 하고 진행)"
    if use_cache and status not in STOP:
        _CACHE[ck] = (now(), res)
    return res


def verify_roles(roles: dict[str, str | None], **kw) -> dict:
    """{역할: 모델} 전부를 검증한다. 같은 모델이 여러 역할이면 역할마다 따로 적는다(캐시 때문에 시험 호출은 역할 수만큼 나가지 않을 수 있다).
    반환: {ok, results, stopped, warnings}."""
    results = [verify_model(role, m, **kw) for role, m in roles.items() if m and not judges.is_off(m)]
    stopped = [r for r in results if r["status"] in STOP]
    return {"ok": not stopped, "results": results, "stopped": stopped,
            "warnings": [f"{r['role']} `{r['model']}`: {r['warning']}" for r in results if r.get("warning")]}


def render_stop(report: dict) -> str:
    lines = ["모델 사전 검증에서 멈췄다. 판정·분류 요청은 한 건도 보내지 않았다:"]
    for r in report.get("stopped", []):
        lines.append(f"- {r.get('role', '?')} `{r.get('model', '?')}`: {r.get('status', '?')} — {r.get('reason', '')}")
    return "\n".join(lines)


def ensure(roles: dict[str, str | None], **kw) -> dict:
    """멈춤 판정이 있으면 PreflightError. 없으면 보고서(경고 포함)를 돌려준다."""
    rep = verify_roles(roles, **kw)
    if not rep["ok"]:
        raise PreflightError(rep)
    return rep


def clear_cache() -> None:
    _CACHE.clear()
