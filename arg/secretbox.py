"""비밀값(제공사 API 키 등)의 암호화 저장: `cryptography` 의 MultiFernet(키 회전 가능).

- 키는 환경 변수 `ARG_SECRET_KEYS` 로만 받는다(쉼표로 여러 개, **첫 번째가 암호화에 쓰는 새 키**, 나머지는 복호화만 하는 이전 키). 값은 K8s Secret 으로 넣는다.
  키는 Fernet 키 형식(32바이트 url-safe base64)이다. `generate_key()` 로 만든다. 키가 없으면 저장·복호화를 거부한다(평문으로 저장하지 않는다).
- 암호문은 DB 에만 둔다. 화면·API·로그·감사 기록에는 암호문도 평문도 내보내지 않고, 구분용으로 평문의 **짧은 지문**(`fingerprint`)만 쓴다.
- 키 회전: 새 키를 목록 맨 앞에 넣고 배포 -> `rotate()` 로 모든 암호문을 새 키로 다시 암호화 -> 이전 키를 목록에서 뺀다.
한계: 마스터 키(ARG_SECRET_KEYS)가 새면 DB 암호문도 풀린다. 키 관리(보관·회수)는 운영자 몫이고, 외부 비밀 관리자 연동은 없다.
"""
from __future__ import annotations

import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken, MultiFernet


class SecretBoxError(RuntimeError):
    pass


def generate_key() -> str:
    return Fernet.generate_key().decode("ascii")


def _keys(env=None) -> list[str]:
    env = os.environ if env is None else env
    return [k.strip() for k in (env.get("ARG_SECRET_KEYS") or "").split(",") if k.strip()]


def _box(env=None) -> MultiFernet:
    keys = _keys(env)
    if not keys:
        raise SecretBoxError("ARG_SECRET_KEYS 가 설정되지 않아 비밀값을 암호화·복호화할 수 없다(평문으로 저장하지 않는다)")
    try:
        return MultiFernet([Fernet(k.encode("ascii")) for k in keys])
    except (ValueError, TypeError):
        raise SecretBoxError("ARG_SECRET_KEYS 의 키 형식이 틀렸다(Fernet 키: 32바이트 url-safe base64)") from None


def available(env=None) -> bool:
    return bool(_keys(env))


def encrypt(plaintext: str, env=None) -> str:
    if not plaintext:
        raise SecretBoxError("빈 값은 저장하지 않는다")
    return _box(env).encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt(ciphertext: str, env=None) -> str:
    try:
        return _box(env).decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except InvalidToken:
        raise SecretBoxError("복호화에 실패했다(키가 바뀌었거나 암호문이 손상됐다)") from None


def rotate(ciphertext: str, env=None) -> str:
    """이전 키로 만든 암호문을 현재 첫 번째 키로 다시 암호화한다."""
    try:
        return _box(env).rotate(ciphertext.encode("ascii")).decode("ascii")
    except InvalidToken:
        raise SecretBoxError("회전할 수 없다(어느 키로도 복호화되지 않는다)") from None


def fingerprint(plaintext: str) -> str:
    """키가 바뀌었는지 구분하기 위한 짧은 지문(평문 sha256 앞 8자). 평문을 복원할 수 없고 화면에 보여 줘도 된다."""
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()[:8]
