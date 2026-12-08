from uuid import UUID
"""Account-holder order history: H-01, H-02 | FR-7, AC-5.2."""
from datetime import timedelta

from sqlalchemy import select

from app.domains.orders.orders.models import Order
from app.shared.utils import utcnow
from tests.conftest import API, auth, submit_order

ME = "/api/v1/me"


async def _register_and_token(client, app, email="owner@example.com", phone="+919900001111"):
    r = await client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "History Owner",
            "phone": phone,
            "email": email,
            "password": "password1234",
        },
    )
    assert r.status_code == 201, r.text
    user_id = r.json()["data"]["user"]["user_id"]
    login = await client.post(
        "/api/v1/auth/login",
        json={"identifier": email, "password": "password1234"},
    )
    assert login.status_code == 200, login.text
    token = login.json()["data"]["access_token"]
    return user_id, {"Authorization": f"Bearer {token}"}


async def test_list_my_orders_requires_auth(client):
    r = await client.get(f"{ME}/orders")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_staff_cannot_use_me_orders(client, app):
    r = await client.get(f"{ME}/orders", headers=auth(app, role="operator"))
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "FORBIDDEN"


async def test_my_orders_history_across_devices(client, app):  # AC-5.2
    user_id, headers = await _register_and_token(client, app)

    # Submit two orders as the account holder (Bearer + draft token).
    o1 = await submit_order(client, files=1, contact={"name": "A", "phone": "+919900001111"}, headers_extra=headers)
    o2 = await submit_order(client, files=2, contact={"name": "A", "phone": "+919900001111"}, headers_extra=headers)
    # Guest order must not appear.
    guest = await submit_order(client, files=1)

    r = await client.get(f"{ME}/orders", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["success"] is True
    orders = body["data"]["orders"]
    ids = {o["order_id"] for o in orders}
    assert o1["order"]["order_id"] in ids
    assert o2["order"]["order_id"] in ids
    assert guest["order"]["order_id"] not in ids
    assert body["meta"]["total_items"] == 2
    # Newest first.
    assert orders[0]["order_id"] == o2["order"]["order_id"]
    assert orders[0]["item_count"] == 2
    assert "pickup_code" in orders[0]
    assert orders[0]["code_status"] == "active"

    # Same history with a second token for the same user (cross-device).
    login2 = await client.post(
        "/api/v1/auth/login",
        json={"identifier": "owner@example.com", "password": "password1234"},
    )
    headers2 = {"Authorization": f"Bearer {login2.json()['data']['access_token']}"}
    r2 = await client.get(f"{ME}/orders", headers=headers2)
    assert {o["order_id"] for o in r2.json()["data"]["orders"]} == ids


async def test_my_orders_status_filter_and_pagination(client, app):
    user_id, headers = await _register_and_token(client, app, email="page@example.com", phone="+919900002222")
    for _ in range(3):
        await submit_order(client, headers_extra=headers)

    r = await client.get(f"{ME}/orders", headers=headers, params={"page": 1, "page_size": 2})
    assert r.status_code == 200
    assert len(r.json()["data"]["orders"]) == 2
    assert r.json()["meta"]["total_items"] == 3
    assert r.json()["meta"]["total_pages"] == 2

    r = await client.get(f"{ME}/orders", headers=headers, params={"status": "awaiting_payment"})
    assert r.status_code == 200
    assert all(o["status"] == "awaiting_payment" for o in r.json()["data"]["orders"])


async def test_get_my_order_detail(client, app):  # H-02
    user_id, headers = await _register_and_token(client, app, email="detail@example.com", phone="+919900003333")
    o = await submit_order(client, files=2, headers_extra=headers)
    oid = o["order"]["order_id"]

    r = await client.get(f"{ME}/orders/{oid}", headers=headers)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["order"]["order_id"] == oid
    assert len(data["order"]["items"]) == 2
    assert data["code_status"] == "active"
    assert data["pickup_code"]
    assert data["status_url"].startswith("/status/")

    # Other account holder cannot see it.
    _, other = await _register_and_token(client, app, email="other@example.com", phone="+919900004444")
    r = await client.get(f"{ME}/orders/{oid}", headers=other)
    assert r.status_code == 404

    # Guest / unauthenticated.
    assert (await client.get(f"{ME}/orders/{oid}")).status_code == 401


async def test_get_my_order_expired_returns_410(client, app):
    user_id, headers = await _register_and_token(client, app, email="exp@example.com", phone="+919900005555")
    o = await submit_order(client, headers_extra=headers)
    oid = o["order"]["order_id"]

    async with app.state.sessionmaker() as s:
        order = await s.get(Order, UUID(str(oid)))
        order.retention_expires_at = utcnow() - timedelta(hours=1)
        await s.commit()

    r = await client.get(f"{ME}/orders/{oid}", headers=headers)
    assert r.status_code == 410
    assert r.json()["error"]["code"] == "ORDER_EXPIRED"


async def test_owner_user_id_stores_full_uuid(client, app):
    """Migration a1b2c3d4e5f6: hyphenated UUID (36 chars) must fit and match JWT sub."""
    user_id, headers = await _register_and_token(
        client, app, email="uuidfit@example.com", phone="+919900006666",
    )
    assert len(user_id) == 36 and user_id.count("-") == 4
    o = await submit_order(client, headers_extra=headers)
    async with app.state.sessionmaker() as s:
        order = await s.get(Order, UUID(str(o["order"]["order_id"])))
        assert str(order.owner_user_id) == str(user_id)
        assert len(str(order.owner_user_id)) == 36
