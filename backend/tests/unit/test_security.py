import time
import uuid

import jwt
import pytest

from app.core.errors import AuthenticationError
from app.core.security import (create_access_token, decode_access_token, hash_password, hash_token, verify_password)


def test_argon2_hash_roundtrip():
    h = hash_password("Secret123abc")
    assert h.startswith("$argon2id$") and "Secret123abc" not in h
    assert verify_password("Secret123abc", h)
    assert not verify_password("wrong", h)
    assert not verify_password("x", "not-a-hash")


def test_hash_token_deterministic():
    assert hash_token("a") == hash_token("a") != hash_token("b")


def test_access_token_roundtrip():
    uid = uuid.uuid4()
    claims = decode_access_token(create_access_token(uid, None, False))
    assert claims["sub"] == str(uid) and claims["typ"] == "access"


def test_tampered_and_alg_none_tokens_rejected():
    tok = create_access_token(uuid.uuid4(), None, True)
    with pytest.raises(AuthenticationError):
        decode_access_token(tok[:-3] + "abc")
    none_tok = jwt.encode({"sub": "x", "typ": "access", "exp": time.time() + 99}, key=None, algorithm="none")
    with pytest.raises(AuthenticationError):
        decode_access_token(none_tok)


def test_wrong_secret_and_wrong_type_rejected():
    bad = jwt.encode({"sub": "x", "typ": "access", "exp": time.time() + 99}, "z" * 40, algorithm="HS256")
    with pytest.raises(AuthenticationError):
        decode_access_token(bad)
    from app.core.config import get_settings
    wrong_typ = jwt.encode({"sub": "x", "typ": "refresh", "exp": time.time() + 99}, get_settings().jwt_secret, algorithm="HS256")
    with pytest.raises(AuthenticationError):
        decode_access_token(wrong_typ)


def test_expired_token_rejected():
    from app.core.config import get_settings
    exp = jwt.encode({"sub": "x", "typ": "access", "exp": time.time() - 10}, get_settings().jwt_secret, algorithm="HS256")
    with pytest.raises(AuthenticationError):
        decode_access_token(exp)
