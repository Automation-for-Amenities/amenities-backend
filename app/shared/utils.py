import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timezone
from uuid import UUID, uuid4

# 31 unambiguous symbols (no 0/O/1/I/L). 12 symbols => 31^12 ≈ 2^59.4 (NFR-3, AC-7.1)
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
CODE_LENGTH = 12


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    """Legacy prefixed string id (prefer new_uuid for table PKs)."""
    return f"{prefix}_{secrets.token_hex(8)}"


def new_uuid() -> UUID:
    """Primary key / FK value for all persisted entities."""
    return uuid4()


def parse_uuid(value: UUID | str) -> UUID:
    """Coerce path/query/JWT string ids to UUID for ORM lookups."""
    return value if isinstance(value, UUID) else UUID(str(value))


def generate_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def verify_token(token: str, token_hash: str) -> bool:
    return hmac.compare_digest(hash_token(token), token_hash)


def generate_pickup_code() -> str:
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    return "-".join(raw[i:i + 4] for i in range(0, CODE_LENGTH, 4))


def normalize_pickup_code(value: str) -> str | None:
    raw = re.sub(r"[\s-]", "", value).upper()
    if len(raw) != CODE_LENGTH or any(c not in CODE_ALPHABET for c in raw):
        return None
    return "-".join(raw[i:i + 4] for i in range(0, CODE_LENGTH, 4))


def hash_pin(pin: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(pin.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}:{digest.hex()}"


_SAFE = re.compile(r"[^\w.\- ()]", re.UNICODE)


def sanitize_filename(name: str | None) -> str:
    base = os.path.basename((name or "file").replace("\\", "/"))
    base = _SAFE.sub("_", base).strip(" .") or "file"
    return base[:120]
