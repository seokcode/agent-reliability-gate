"""App 인증: JWT(RS256, 유효 10분 미만) -> 설치 토큰(유효 1시간).

비공개 키는 환경 변수로만 받는다(`ARG_GITHUB_APP_PRIVATE_KEY` 값 또는 `ARG_GITHUB_APP_PRIVATE_KEY_FILE` 경로). 서명은 `cryptography` 로 한다
(선택 의존성: `pip install arg-gate[github-app]`). 설치 토큰은 메모리에만 두고 만료 직전에 새로 받는다.
"""
from __future__ import annotations

import base64
import json
import os
import time
from typing import Callable

HttpFn = Callable[..., tuple]
JWT_TTL_S = 540                 # GitHub 상한은 10분이다
CLOCK_SKEW_S = 60               # 서버 시계가 조금 빨라도 되도록 iat 를 앞당긴다
TOKEN_REUSE_MARGIN_S = 300      # 만료 5분 전부터는 새로 받는다


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def load_private_key(env=None) -> str | None:
    env = os.environ if env is None else env
    if env.get("ARG_GITHUB_APP_PRIVATE_KEY"):
        return env["ARG_GITHUB_APP_PRIVATE_KEY"].replace("\\n", "\n")
    f = env.get("ARG_GITHUB_APP_PRIVATE_KEY_FILE")
    if f:
        with open(f, encoding="utf-8") as fh:
            return fh.read()
    return None


def rs256_signer(pem: str) -> Callable[[bytes], bytes]:
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
    except ImportError:
        raise RuntimeError("GitHub App JWT 서명에 cryptography 가 필요하다(pip install 'arg-gate[github-app]')") from None
    key = serialization.load_pem_private_key(pem.encode("utf-8"), password=None)
    return lambda data: key.sign(data, padding.PKCS1v15(), hashes.SHA256())


def make_app_jwt(app_id: str | int, signer: Callable[[bytes], bytes], now: float | None = None) -> str:
    t = int(now if now is not None else time.time())
    head = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64(json.dumps({"iat": t - CLOCK_SKEW_S, "exp": t + JWT_TTL_S, "iss": str(app_id)}, separators=(",", ":")).encode())
    signing_input = f"{head}.{body}".encode("ascii")
    return f"{head}.{body}.{_b64(signer(signing_input))}"


class TokenProvider:
    """설치 토큰을 받아 메모리에만 둔다. 같은 설치의 토큰은 만료 전까지 재사용한다."""

    def __init__(self, app_id, signer: Callable[[bytes], bytes], http: HttpFn, api_base: str = "https://api.github.com",
                 clock: Callable[[], float] = time.time):
        self.app_id, self.signer, self.http, self.api, self.clock = app_id, signer, http, api_base.rstrip("/"), clock
        self._cache: dict[int, tuple[str, float]] = {}

    def token(self, installation_id: int) -> str:
        now = self.clock()
        hit = self._cache.get(installation_id)
        if hit and hit[1] - now > TOKEN_REUSE_MARGIN_S:
            return hit[0]
        jwt = make_app_jwt(self.app_id, self.signer, now)
        status, _, body = self.http("POST", f"{self.api}/app/installations/{installation_id}/access_tokens",
                                    {"Authorization": f"Bearer {jwt}", "Accept": "application/vnd.github+json"}, None)
        if status not in (200, 201):
            raise PermissionError(f"설치 토큰을 받지 못했다(HTTP {status})")
        d = json.loads(body)
        exp = _parse_expiry(d.get("expires_at"), now)
        self._cache[installation_id] = (d["token"], exp)
        return d["token"]


def _parse_expiry(s: str | None, now: float) -> float:
    if not s:
        return now + 3600
    import calendar
    return float(calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ")))
