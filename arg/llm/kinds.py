"""모델 제공사 종류(이슈 #324 MVP): 기본 주소, 허용 도메인, 모델 목록 경로와 인증 헤더, LiteLLM 모델 접두사.

`openai_compatible` 은 임의의 OpenAI 호환 서버(자체 호스팅 등)이고 base_url 이 필수다. 나머지는 base_url 을 주지 않으면 기본 주소를 쓰고, 주더라도
허용 도메인 안이어야 한다. 종류를 더하려면 여기에 한 항목만 추가한다(SSRF 검사·암호화·감사는 공통).
Anthropic 의 모델 목록 헤더(`x-api-key`, `anthropic-version`)는 제공사 공식 API 규약이다. 이 모듈의 값은 이번 구현에서 **실제 호출로 확인하지 않았다**(시험은 가짜 응답).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Kind:
    key: str
    label: str
    default_base_url: str | None
    allow_hosts: tuple[str, ...] | None      # None 이면 임의의 공인 호스트(그래도 SSRF 검사는 한다)
    models_path: str
    litellm_prefix: str                       # LiteLLM model 항목의 접두사 (예: openai/solar-pro4)
    needs_api_base: bool                      # LiteLLM 에 api_base 를 함께 줘야 하는가

    def headers(self, api_key: str) -> dict:
        if self.key == "anthropic":
            return {"x-api-key": api_key, "anthropic-version": "2023-06-01", "Accept": "application/json"}
        return {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}


KINDS: dict[str, Kind] = {
    "openai": Kind("openai", "OpenAI", "https://api.openai.com", ("api.openai.com",), "/v1/models", "openai/", False),
    "upstage": Kind("upstage", "Upstage", "https://api.upstage.ai", ("api.upstage.ai",), "/v1/models", "openai/", True),
    "anthropic": Kind("anthropic", "Anthropic", "https://api.anthropic.com", ("api.anthropic.com",), "/v1/models", "anthropic/", False),
    "openai_compatible": Kind("openai_compatible", "OpenAI 호환(자체 서버)", None, None, "/v1/models", "openai/", True),
}


def get(kind: str) -> Kind:
    if kind not in KINDS:
        raise ValueError(f"지원하지 않는 제공사 종류: {kind} (가능: {', '.join(KINDS)})")
    return KINDS[kind]
