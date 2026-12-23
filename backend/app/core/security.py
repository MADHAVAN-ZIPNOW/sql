"""Password hashing (Argon2id), JWT access tokens and opaque token helpers."""
import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import get_settings
from app.core.errors import AuthenticationError

_ph = PasswordHasher()  # Argon2id defaults
# Pre-computed hash used to equalise timing when the user does not exist.
DUMMY_HASH = _ph.hash("dummy-password-for-timing")


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _ph.verify(hashed, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(hashed: str) -> bool:
    return _ph.check_needs_rehash(hashed)


def new_opaque_token() -> str:
    return secrets.token_urlsafe(48)


def hash_token(token: str) -> str:
    """SHA-256 of a high-entropy random token (safe without salt)."""
    return hashlib.sha256(token.encode()).hexdigest()


def create_access_token(user_id: uuid.UUID, org_id: uuid.UUID | None, is_super_admin: bool) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user_id), "org": str(org_id) if org_id else None, "sa": is_super_admin,
               "iat": now, "exp": now + timedelta(minutes=s.access_token_minutes),
               "jti": uuid.uuid4().hex, "typ": "access"}
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


def decode_access_token(token: str) -> dict:
    s = get_settings()
    try:
        data = jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm],
                          options={"require": ["exp", "sub", "typ"]})
    except jwt.PyJWTError as e:
        raise AuthenticationError("Invalid or expired token") from e
    if data.get("typ") != "access":
        raise AuthenticationError("Invalid token type")
    return data
