"""Envelope encryption for secrets at rest (external DB passwords, MFA secrets).

Each value gets its own random 256-bit data key (DEK). The DEK encrypts the value with AES-256-GCM and is itself
wrapped with the key-encryption key (KEK) from configuration (Azure Key Vault in production).
Format: ``v1.<key_id>.<b64 wrapped_dek>.<b64 nonce+ciphertext>``
"""
import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings


class CryptoError(Exception):
    pass


def _kek() -> bytes:
    raw = get_settings().encryption_key
    try:
        key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except Exception as e:
        raise CryptoError("ENCRYPTION_KEY is not valid base64") from e
    if len(key) != 32:
        raise CryptoError("ENCRYPTION_KEY must decode to 32 bytes")
    return key


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s)


def encrypt_secret(plaintext: str, aad: bytes = b"") -> str:
    """`aad` binds the ciphertext to a context (e.g. the connection id) so it cannot be swapped between rows."""
    dek, n1, n2 = AESGCM.generate_key(256), os.urandom(12), os.urandom(12)
    wrapped = n1 + AESGCM(_kek()).encrypt(n1, dek, b"dek")
    ct = n2 + AESGCM(dek).encrypt(n2, plaintext.encode(), aad)
    return f"v1.{get_settings().encryption_key_id}.{_b64(wrapped)}.{_b64(ct)}"


def decrypt_secret(token: str, aad: bytes = b"") -> str:
    try:
        version, _key_id, w, c = token.split(".")
        if version != "v1":
            raise CryptoError("Unsupported ciphertext version")
        wrapped, ct = _unb64(w), _unb64(c)
        dek = AESGCM(_kek()).decrypt(wrapped[:12], wrapped[12:], b"dek")
        return AESGCM(dek).decrypt(ct[:12], ct[12:], aad).decode()
    except (InvalidTag, ValueError) as e:
        raise CryptoError("Unable to decrypt secret") from e
