import jwt

from app.domains.identity.security import (
    generate_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)


def test_password_hash_and_verify() -> None:
    password = "correct-horse-battery-staple"
    hashed = hash_password(password)

    assert hashed != password
    assert verify_password(password, hashed)
    assert not verify_password("wrong-password", hashed)


def test_refresh_tokens_are_random_and_stored_as_hashes() -> None:
    first = generate_refresh_token()
    second = generate_refresh_token()

    assert first != second
    assert len(hash_refresh_token(first)) == 64
    assert hash_refresh_token(first) != first


def test_access_token_contains_access_type_version_and_configured_expiry() -> None:
    token = generate_access_token(
        user_id="usr_test",
        role="account_holder",
        token_version=3,
        secret_key="test-secret-key-with-enough-entropy",
        expires_minutes=15,
        algorithm="HS256",
    )
    claims = jwt.decode(token, "test-secret-key-with-enough-entropy", algorithms=["HS256"])

    assert claims["sub"] == "usr_test"
    assert claims["role"] == "account_holder"
    assert claims["type"] == "access"
    assert claims["tv"] == 3
    assert claims["exp"] - claims["iat"] == 900
