"""services.crypto: Fernet round trip and key masking."""
from __future__ import annotations

import pytest
from cryptography.fernet import Fernet

from app.services import crypto


@pytest.fixture(autouse=True)
def _fernet_key(monkeypatch):
    monkeypatch.setenv("FERNET_KEY", Fernet.generate_key().decode())


def test_round_trip_unicode():
    secret = "sk-or-v1-abc123-کلیل-مفتاح"
    token = crypto.encrypt(secret)
    assert token != secret and secret not in token
    assert crypto.decrypt(token) == secret
    assert crypto.encrypt(secret) != token        # Fernet tokens are randomised


def test_decrypt_with_other_key_fails(monkeypatch):
    token = crypto.encrypt("sk-test-123456789")
    monkeypatch.setenv("FERNET_KEY", Fernet.generate_key().decode())
    with pytest.raises(ValueError):
        crypto.decrypt(token)
    with pytest.raises(ValueError):
        crypto.decrypt("not-a-token")


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("FERNET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="FERNET_KEY"):
        crypto.encrypt("x")


# Obviously fake key shapes, assembled at runtime so no key-like literal sits in the repository
# (keeps secret scanners and GitHub push protection quiet).
_FILL = "x" * 28


@pytest.mark.parametrize("plain,expected", [
    ("sk-or-v1-" + _FILL + "a1b2", "sk-or-...a1b2"),
    ("sk-ant-" + "api03-" + _FILL + "1234", "sk-ant-...1234"),
    ("sk-proj-" + _FILL + "9876", "sk-proj-...9876"),
    ("AI" + "zaSyD-" + _FILL + "wxyz", "AIzaS...wxyz"),
    ("gsk_" + "a" + _FILL + "5678", "gsk_a...5678"),
    ("", ""),
])
def test_mask(plain, expected):
    assert crypto.mask(plain) == expected


def test_mask_short_keys_reveal_little():
    for plain in ("abc", "abcdefgh", "abcdefghijkl"):
        m = crypto.mask(plain)
        assert plain not in m
        assert len(m.replace(".", "").replace("*", "")) <= 2
