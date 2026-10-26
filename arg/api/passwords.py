"""비밀번호 해시(#83). 표준 라이브러리 `hashlib.scrypt` 만 쓴다(새 의존성 0, OWASP 허용).

저장 형식은 파라미터를 포함한 자기 기술 문자열 ``scrypt$n$r$p$salt_hex$hash_hex`` 이라, 나중에 파라미터를
올려도 기존 해시를 검증할 수 있고 `needs_rehash` 로 재해시 시점을 판단한다. 평문 비밀번호는 저장·로그하지 않는다.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets

SCHEME = "scrypt"
# OWASP 권고 수준(2024): n=2^14, r=8, p=1, 32바이트 유도.
N = 16384
R = 8
P = 1
DKLEN = 32
SALT_BYTES = 16
# 해시 비용을 노린 DoS 방지: 과도하게 긴 입력을 해시 전에 거부한다.
MAX_PASSWORD_BYTES = 1024
MIN_PASSWORD_CHARS = 8

# 존재하지 않는 사용자에도 동일한 시간을 쓰기 위한 고정 더미(비밀 아님).
_DUMMY_SALT = b"\x00" * SALT_BYTES
_DUMMY_PASSWORD = b"arg-dummy-password-for-timing"


def _encode(pw: str) -> bytes:
    data = pw.encode("utf-8")
    if len(data) > MAX_PASSWORD_BYTES:
        raise ValueError(f"비밀번호는 {MAX_PASSWORD_BYTES}바이트를 넘을 수 없습니다")
    return data


def _derive(pw: bytes, salt: bytes, n: int, r: int, p: int, dklen: int) -> bytes:
    return hashlib.scrypt(pw, salt=salt, n=n, r=r, p=p, dklen=dklen)


def _parse(stored: str) -> tuple[int, int, int, bytes, bytes]:
    scheme, n, r, p, salt_hex, hash_hex = stored.split("$")
    if scheme != SCHEME:
        raise ValueError("알 수 없는 스킴")
    return int(n), int(r), int(p), bytes.fromhex(salt_hex), bytes.fromhex(hash_hex)


def hash_password(pw: str) -> str:
    """비밀번호를 해시해 파라미터 포함 자기 기술 문자열을 반환한다. 길이 상한 초과 시 ValueError."""
    data = _encode(pw)
    salt = secrets.token_bytes(SALT_BYTES)
    digest = _derive(data, salt, N, R, P, DKLEN)
    return f"{SCHEME}${N}${R}${P}${salt.hex()}${digest.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    """저장 해시와 상수시간 비교. 파싱 실패 등 어떤 예외에도 예외를 던지지 않고 False."""
    try:
        n, r, p, salt, expected = _parse(stored)
        digest = _derive(_encode(pw), salt, n, r, p, len(expected))
    except Exception:
        return False
    return hmac.compare_digest(digest, expected)


def needs_rehash(stored: str) -> bool:
    """저장 파라미터가 현재 설정과 다르면(또는 파싱 불가면) True."""
    try:
        n, r, p, _, digest = _parse(stored)
    except Exception:
        return True
    return (n, r, p, len(digest)) != (N, R, P, DKLEN)


def dummy_verify() -> bool:
    """존재하지 않는 사용자의 로그인에서도 scrypt 를 한 번 돌려 응답 시간을 맞춘다. 항상 False."""
    _derive(_DUMMY_PASSWORD, _DUMMY_SALT, N, R, P, DKLEN)
    return False
