"""Logout must invalidate outstanding access tokens via users.token_version (Option C)."""

import pytest

from tests.conftest import API, auth_user, login_user, register_user


@pytest.mark.asyncio
async def test_logout_invalidates_access_token_for_me(client):
    """After logout, the same access token must not authenticate /auth/me."""
    await register_user(client, phone="+27111111111", email="logout1@example.com")
    login = await login_user(client, identifier="+27111111111")
    assert login.status_code == 200, login.text
    data = login.json()["data"]
    access = data["access_token"]
    refresh = data["refresh_token"]
    headers = {"Authorization": f"Bearer {access}"}

    me = await client.get(f"{API}/auth/me", headers=headers)
    assert me.status_code == 200, me.text

    logout = await client.post(f"{API}/auth/logout", json={"refresh_token": refresh})
    assert logout.status_code == 200, logout.text

    me_after = await client.get(f"{API}/auth/me", headers=headers)
    assert me_after.status_code == 401, me_after.text


@pytest.mark.asyncio
async def test_logout_revokes_all_refresh_tokens(client):
    """Global logout: refresh tokens from other sessions also become unusable."""
    await register_user(client, phone="+27111111112", email="logout2@example.com")
    login_a = await login_user(client, identifier="+27111111112")
    login_b = await login_user(client, identifier="+27111111112")
    assert login_a.status_code == 200 and login_b.status_code == 200
    refresh_a = login_a.json()["data"]["refresh_token"]
    refresh_b = login_b.json()["data"]["refresh_token"]
    access_b = login_b.json()["data"]["access_token"]

    logout = await client.post(f"{API}/auth/logout", json={"refresh_token": refresh_a})
    assert logout.status_code == 200, logout.text

    # Both refresh tokens rejected.
    for rt in (refresh_a, refresh_b):
        r = await client.post(f"{API}/auth/refresh", json={"refresh_token": rt})
        assert r.status_code == 401, r.text

    # Access token from the other session also dead (token_version bumped).
    me = await client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {access_b}"})
    assert me.status_code == 401, me.text


@pytest.mark.asyncio
async def test_login_after_logout_issues_fresh_tokens(client):
    await register_user(client, phone="+27111111113", email="logout3@example.com")
    login = await login_user(client, identifier="+27111111113")
    refresh = login.json()["data"]["refresh_token"]
    await client.post(f"{API}/auth/logout", json={"refresh_token": refresh})

    again = await login_user(client, identifier="+27111111113")
    assert again.status_code == 200, again.text
    access = again.json()["data"]["access_token"]
    me = await client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {access}"})
    assert me.status_code == 200, me.text


@pytest.mark.asyncio
async def test_optional_principal_treats_stale_token_as_guest(client, app):
    """Invalid/stale Bearer must not attach owner_user_id (guest path stays open)."""
    headers = await auth_user(client, phone="+27111111114", email="logout4@example.com")
    # Force logout by bumping version via a second login session + logout.
    login2 = await login_user(client, identifier="+27111111114")
    await client.post(f"{API}/auth/logout", json={"refresh_token": login2.json()["data"]["refresh_token"]})

    # Stale access token from auth_user — draft create must still succeed as guest.
    r = await client.post(f"{API}/drafts", headers=headers)
    assert r.status_code == 201, r.text
