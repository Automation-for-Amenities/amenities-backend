from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from app.domains.identity.security import hash_refresh_token
from app.domains.identity.services import IdentityService


def test_build_refresh_token_record_hashes_token_and_sets_expiry():
    issued_at = datetime(2026, 12, 12, 10, 30, tzinfo=timezone.utc)
    raw_token = "opaque-refresh-token"
    user_id = uuid4()
    service = IdentityService(
        session=None,
        config=None,
        settings=SimpleNamespace(REFRESH_TOKEN_EXPIRE_DAYS=14),
    )

    record = service._build_refresh_token_record(user_id, raw_token, issued_at)

    assert record.user_id == user_id
    assert record.token_hash == hash_refresh_token(raw_token)
    assert record.token_hash != raw_token
    assert record.created_at == issued_at
    assert record.expires_at == issued_at + timedelta(days=14)
    assert record.revoked_at is None
