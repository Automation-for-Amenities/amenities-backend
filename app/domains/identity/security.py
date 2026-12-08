"""Password and token primitives for the identity domain."""

import hashlib
import secrets
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.shared.utils import utcnow

password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return password_hasher.verify(hashed, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def generate_access_token(
    user_id: str,
    role: str,
    token_version: int,
    secret_key: str,
    expires_minutes: int,
    algorithm: str,
) -> str:
    """Issue a short-lived access JWT. `token_version` must match users.token_version or the token is rejected."""
    now = utcnow()
    payload = {
        "sub": user_id,
        "role": role,
        "tv": int(token_version),
        "iat": now,
        "exp": now + timedelta(minutes=expires_minutes),
        "type": "access",
    }
    return jwt.encode(payload, secret_key, algorithm=algorithm)


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
