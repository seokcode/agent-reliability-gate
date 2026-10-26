"""scrypt 비밀번호 모듈 (#83)."""
from __future__ import annotations

import pytest

from arg.api import passwords as pw


def test_hash_verify_roundtrip():
    h = pw.hash_password("correct horse battery staple")
    assert pw.verify_password("correct horse battery staple", h)
    assert not pw.verify_password("wrong", h)


def test_verify_never_raises_on_garbage():
    assert pw.verify_password("x", "not-a-valid-hash") is False
    assert pw.verify_password("x", "scrypt$bad") is False


def test_needs_rehash():
    assert pw.needs_rehash("garbage") is True
    assert pw.needs_rehash(pw.hash_password("abc12345")) is False


def test_max_length_guard():
    with pytest.raises(ValueError):
        pw.hash_password("a" * (pw.MAX_PASSWORD_BYTES + 1))


def test_dummy_verify_is_false():
    assert pw.dummy_verify() is False


def test_hashes_are_salted_unique():
    assert pw.hash_password("same") != pw.hash_password("same")
