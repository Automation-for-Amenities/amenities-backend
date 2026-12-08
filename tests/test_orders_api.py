from uuid import UUID
import io
import time
import zipfile
from datetime import timedelta

from sqlalchemy import func, select

from app.domains.administration.models import AuditLog
from app.domains.orders.orders.models import Order, OrderItem, Payment
from app.domains.orders.orders.service import OrderService
from app.shared.utils import generate_pickup_code, generate_token, utcnow
from tests.conftest import API, auth, idem, order_files, submit_order

STAFF = "/api/v1/staff"
ADMIN = "/api/v1/admin"


async def audit_actions(app, order_id=None):
    async with app.state.sessionmaker() as s:
        q = select(AuditLog)
        if order_id:
            q = q.where(AuditLog.order_id == UUID(str(order_id)))
        return list(await s.scalars(q.order_by(AuditLog.timestamp)))


# ---------------------------------------------------------------- G-12 / G-13
async def test_lookup_by_code_any_holder(client, app):  # AC-1.2, AC-2.1, AC-2.2
    o = await submit_order(client, files=3)
    code = o["pickup_code"]
    for variant in (code, code.lower(), code.replace("-", " ")):
        r = await client.post(f"{API}/orders/lookup", json={"code": variant})  # no auth, "another device"
        assert r.status_code == 200
        d = r.json()["data"]
        assert d["order"]["order_id"] == o["order"]["order_id"] and len(d["order"]["items"]) == 3
        assert d["capabilities"] == {"can_view_status": True, "can_modify_settings": False, "can_regenerate_code": False}
    log = [a for a in await audit_actions(app, o["order"]["order_id"]) if a.action == "code_accessed"]
    assert len(log) == 3 and log[0].actor_type == "guest"


async def test_unknown_and_malformed_codes_look_identical_and_are_throttled(client, app):  # AC-7.1
    bodies = []
    for code in (generate_pickup_code(), "not-a-code", "0000-0000-0000"):
        r = await client.post(f"{API}/orders/lookup", json={"code": code})
        assert r.status_code == 404
        bodies.append(r.json()["error"])
    assert bodies[0] == bodies[1] == bodies[2]
    for _ in range(7):
        await client.post(f"{API}/orders/lookup", json={"code": generate_pickup_code()})
    r = await client.post(f"{API}/orders/lookup", json={"code": generate_pickup_code()})
    assert r.status_code == 429 and "retry-after" in r.headers
    failed = [a for a in await audit_actions(app) if a.action == "code_lookup_failed"]
    assert len(failed) == 10 and all("code" not in (a.details or {}) or a.details["code"] == "code" for a in failed)


async def test_status_link(client):  # AC-1.3
    o = await submit_order(client)
    r = await client.get(f"{API}/status/{o['status_token']}")
    assert r.status_code == 200
    assert r.json()["data"]["order"]["status"] == "awaiting_payment"
    assert r.headers["cache-control"] == "no-store"
    assert (await client.get(f"{API}/status/{generate_token(16)}")).status_code == 404


# ---------------------------------------------------------------- payments
async def test_online_payment_and_idempotency(client, app):  # FR-11.8
    o = await submit_order(client, files=2, settings={"copies": 1})
    tok, total = o["status_token"], o["order"]["pricing"]["total"]
    url = f"{API}/status/{tok}/payment"
    base = {"method": "online", "reference": "TXN-1"}
    assert (await client.post(url, headers=idem(), json={**base, "amount": "1.00"})).status_code == 422
    assert (await client.post(url, headers=idem(), json={"method": "counter", "amount": total})).status_code == 422
    assert (await client.post(url, json={**base, "amount": total})).status_code == 422  # key required
    key = idem()
    r1 = await client.post(url, headers=key, json={**base, "amount": total})
    assert r1.status_code == 201 and r1.json()["data"]["order_status"] == "paid"
    r2 = await client.post(url, headers=key, json={**base, "amount": total})  # safe retry
    assert r2.status_code == 201 and r2.json()["data"]["payment"]["payment_id"] == r1.json()["data"]["payment"]["payment_id"]
    assert (await client.post(url, headers=idem(), json={**base, "amount": total})).status_code == 409
    async with app.state.sessionmaker() as s:
        assert await s.scalar(select(func.count()).select_from(Payment)) == 1
    assert (await client.get(f"{API}/status/{tok}")).json()["data"]["order"]["status"] == "paid"


# ---------------------------------------------------------------- staff auth (AC-3.3)
async def test_staff_endpoints_require_staff_role(client, app):
    o = await submit_order(client)
    oid, item = o["order"]["order_id"], o["order"]["items"][0]["item_id"]
    calls = [("post", f"{STAFF}/orders/lookup", {"json": {"code": o["pickup_code"]}}),
             ("get", f"{STAFF}/orders", {}), ("get", f"{STAFF}/orders/{oid}", {}),
             ("get", f"{STAFF}/orders/{oid}/items/{item}/file", {}),
             ("get", f"{STAFF}/orders/{oid}/files/archive", {}),
             ("post", f"{STAFF}/orders/{oid}/status", {"json": {"status": "printing"}})]
    for method, url, kw in calls:
        r = await getattr(client, method)(url, **kw)
        assert r.status_code == 401 and r.json()["success"] is False, url
        r = await getattr(client, method)(url, headers={"Authorization": "Bearer garbage"}, **kw)
        assert r.status_code == 401, url
        r = await getattr(client, method)(url, headers=auth(app, "account_holder"), **kw)
        assert r.status_code == 403, url
        assert b"%PDF" not in r.content
    assert (await client.get(f"{STAFF}/orders/{oid}", headers=auth(app))).status_code == 200


async def test_staff_lookup_detail(client, app):  # S-01, S-03
    o = await submit_order(client, files=2, contact={"name": "Ravi Kumar", "phone": "+91 98765 43210"})
    r = await client.post(f"{STAFF}/orders/lookup", headers=auth(app), json={"code": o["pickup_code"]})
    d = r.json()["data"]["order"]
    assert d["contact"] == {"name": "Ravi Kumar", "phone": "+919876543210"} and d["payment"] is None
    assert [i["settings"] for i in d["items"]] == [i["settings"] for i in o["order"]["items"]]  # AC-9.2


# ---------------------------------------------------------------- state machine
async def status_of(client, app, oid, target, **kw):
    return await client.post(f"{STAFF}/orders/{oid}/status", headers=auth(app), json={"status": target, **kw})


async def test_state_machine_and_payment_rules(client, app):  # AC-1.4, AC-1.5
    o = await submit_order(client)
    oid, total = o["order"]["order_id"], o["order"]["pricing"]["total"]
    assert o["order"]["status"] == "awaiting_payment"
    for bad in ("collected", "ready_for_collection", "paid", "expired", "awaiting_payment"):
        r = await status_of(client, app, oid, bad)
        assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_TRANSITION", bad
    assert (await status_of(client, app, oid, "printing")).status_code == 200  # printing before payment
    assert (await status_of(client, app, oid, "ready_for_collection")).status_code == 200
    r = await status_of(client, app, oid, "collected")
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONFLICT"  # unpaid
    pay = await client.post(f"{STAFF}/orders/{oid}/payments", headers={**auth(app), **idem()},
                            json={"method": "counter", "amount": total})
    assert pay.status_code == 201 and pay.json()["data"]["order_status"] == "ready_for_collection"
    st = (await client.get(f"{API}/status/{o['status_token']}")).json()["data"]["order"]
    assert st["status"] == "ready_for_collection" and st["payment_status"] == "paid"  # FR-4.3
    assert (await status_of(client, app, oid, "collected", note="Ravi")).status_code == 200
    assert (await status_of(client, app, oid, "printing")).status_code == 409
    acts = await audit_actions(app, oid)
    changes = [a.details for a in acts if a.action == "status_changed"]
    assert [(c["from"], c["to"]) for c in changes] == [("awaiting_payment", "printing"), ("printing", "ready_for_collection"),
                                                       ("ready_for_collection", "collected")]
    assert all(a.actor_user_id is not None for a in acts if a.action in ("status_changed", "payment_recorded"))


async def test_counter_payment_moves_awaiting_to_paid(client, app):
    o = await submit_order(client)
    oid, total = o["order"]["order_id"], o["order"]["pricing"]["total"]
    r = await client.post(f"{STAFF}/orders/{oid}/payments", headers={**auth(app), **idem()},
                          json={"method": "counter", "amount": total})
    assert r.json()["data"]["order_status"] == "paid"
    r = await client.post(f"{STAFF}/orders/{oid}/payments", headers={**auth(app), **idem()},
                          json={"method": "counter", "amount": total})
    assert r.status_code == 409
    assert (await status_of(client, app, oid, "printing")).status_code == 200


async def test_admin_override_needs_reason_and_is_audited(client, app):  # AC-1.5
    o = await submit_order(client)
    oid = o["order"]["order_id"]
    await status_of(client, app, oid, "printing")
    await status_of(client, app, oid, "ready_for_collection")
    url = f"{ADMIN}/orders/{oid}/status"
    assert (await client.post(url, headers=auth(app, "operator"), json={"status": "collected", "reason": "x" * 5})).status_code == 403
    assert (await client.post(url, headers=auth(app, "administrator"), json={"status": "collected"})).status_code == 422
    from tests.conftest import ensure_user
    admin_sub = str(__import__("uuid").uuid4())
    await ensure_user(app, admin_sub, role="administrator")
    r = await client.post(url, headers=auth(app, "administrator", admin_sub),
                          json={"status": "collected", "reason": "Customer paid cash, staff forgot"})
    assert r.status_code == 200 and r.json()["data"]["status"] == "collected"
    acts = await audit_actions(app, oid)
    ov = [a for a in acts if a.action == "status_changed"][-1]
    assert ov.details["override"] is True and "forgot" in ov.details["reason"] and str(ov.actor_user_id) == admin_sub
    assert any(a.action == "admin_action" for a in acts)


async def test_mark_printed(client, app):  # S-08, FR-11.6
    o = await submit_order(client, files=2)
    oid, ids = o["order"]["order_id"], [i["item_id"] for i in o["order"]["items"]]
    url = lambda i: f"{STAFF}/orders/{oid}/items/{i}/printed"
    assert (await client.post(url(ids[0]), headers=auth(app), json={"printed": True})).status_code == 409
    await status_of(client, app, oid, "printing")
    r1 = await client.post(url(ids[0]), headers=auth(app), json={"printed": True})
    assert r1.json()["data"]["all_items_printed"] is False and r1.json()["data"]["suggested_next_status"] is None
    r2 = await client.post(url(ids[1]), headers=auth(app), json={"printed": True})
    assert r2.json()["data"]["suggested_next_status"] == "ready_for_collection"
    st = (await client.get(f"{API}/status/{o['status_token']}")).json()["data"]["order"]
    assert st["status"] == "printing"  # never advanced automatically
    assert (await client.post(url("itm_nope"), headers=auth(app), json={"printed": True})).status_code == 404


# ---------------------------------------------------------------- search (AC-3.1)
async def test_search_filters(client, app):
    a = await submit_order(client, contact={"name": "Ravi Kumar", "phone": "+919876543210"})
    b = await submit_order(client, contact={"name": "Anita Devi", "phone": "+919812345678"})
    h = auth(app)
    q = lambda **p: client.get(f"{STAFF}/orders", headers=h, params=p)
    assert (await q(code=a["pickup_code"])).json()["data"]["orders"][0]["order_id"] == a["order"]["order_id"]
    assert [o["contact_name"] for o in (await q(phone="98123")).json()["data"]["orders"]] == ["Anita Devi"]
    assert [o["contact_name"] for o in (await q(name="rav")).json()["data"]["orders"]] == ["Ravi Kumar"]
    assert (await q(name="%")).json()["meta"]["total_items"] == 0  # wildcard is escaped
    assert (await q(status="awaiting_payment")).json()["meta"]["total_items"] == 2
    assert (await q(status="printing")).json()["meta"]["total_items"] == 0
    now = utcnow()
    assert (await q(**{"from": (now - timedelta(minutes=5)).isoformat(), "to": (now + timedelta(minutes=5)).isoformat()})).json()["meta"]["total_items"] == 2
    assert (await q(**{"to": (now - timedelta(days=1)).isoformat()})).json()["meta"]["total_items"] == 0
    r = await q(page_size=1)
    assert r.json()["meta"]["total_pages"] == 2 and len(r.json()["data"]["orders"]) == 1
    assert (await q(page_size=500)).status_code == 422 and (await q(code="bad")).status_code == 422


async def test_search_performance_1000_orders(client, app):  # AC-3.1: <= 2 s on 1,000 orders
    now = utcnow()
    async with app.state.sessionmaker() as s:
        from uuid import uuid4
        s.add_all([Order(id=uuid4(), pickup_code=generate_pickup_code(), status_token=generate_token(16),
                         status="awaiting_payment", payment_status="unpaid", payment_method="counter",
                         contact_name=f"Customer {i}", contact_phone=f"+9198{i:08d}", currency="INR", total=10,
                         created_at=now - timedelta(minutes=i), updated_at=now,
                         retention_expires_at=now + timedelta(hours=48)) for i in range(1000)])
        await s.commit()
    h = auth(app)
    for params in ({"phone": "00000042"}, {"name": "customer 77"}, {"status": "awaiting_payment"}):
        t = time.perf_counter()
        r = await client.get(f"{STAFF}/orders", headers=h, params=params)
        assert r.status_code == 200 and time.perf_counter() - t < 2.0
    assert (await client.get(f"{STAFF}/orders", headers=h, params={"phone": "00000042"})).json()["meta"]["total_items"] == 1


# ---------------------------------------------------------------- downloads (AC-7.2)
async def test_download_file_and_archive(client, app):
    o = await submit_order(client, files=3, pages=2)
    oid, items = o["order"]["order_id"], o["order"]["items"]
    r = await client.get(f"{STAFF}/orders/{oid}/items/{items[0]['item_id']}/file", headers=auth(app))
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert r.headers["content-type"] == "application/pdf" and r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-disposition"].startswith("attachment") and "doc0.pdf" in r.headers["content-disposition"]
    assert r.headers["cache-control"] == "no-store"
    assert (await client.get(f"{STAFF}/orders/{oid}/items/itm_nope/file", headers=auth(app))).status_code == 404
    z = await client.get(f"{STAFF}/orders/{oid}/files/archive", headers=auth(app))
    assert z.status_code == 200 and z.headers["content-type"] == "application/zip"
    assert zipfile.ZipFile(io.BytesIO(z.content)).namelist() == ["01_doc0.pdf", "02_doc1.pdf", "03_doc2.pdf"]
    assert "order-" + o["pickup_code"].replace("-", "") in z.headers["content-disposition"]
    assert len([a for a in await audit_actions(app, oid) if a.action == "file_downloaded"]) == 2


# ---------------------------------------------------------------- retention (AC-4.x, AC-9.7)
async def test_expiry_deletes_all_files_and_answers_expired(client, app):
    o = await submit_order(client, files=3, contact={"name": "Ravi", "phone": "+919876543210"})
    oid, item = o["order"]["order_id"], o["order"]["items"][0]["item_id"]
    await status_of(client, app, oid, "printing")
    assert len(order_files(app)) == 3
    async with app.state.sessionmaker() as s:
        (await s.get(Order, UUID(str(oid)))).retention_expires_at = utcnow() - timedelta(seconds=1)
        await s.commit()
    # Even before the sweeper runs, nothing is served (AC-4.1) and the answer is clear (AC-4.3).
    for r in (await client.post(f"{API}/orders/lookup", json={"code": o["pickup_code"]}),
              await client.get(f"{API}/status/{o['status_token']}"),
              await client.get(f"{STAFF}/orders/{oid}/items/{item}/file", headers=auth(app)),
              await client.get(f"{STAFF}/orders/{oid}/files/archive", headers=auth(app))):
        assert r.status_code == 410 and r.json()["error"]["code"] == "ORDER_EXPIRED" and not r.content.startswith(b"%PDF")
    async with app.state.sessionmaker() as s:
        n = await OrderService(s, await app.state.config_provider.get(), app.state.storage).expire_due_orders()
    assert n == 1 and order_files(app) == []
    async with app.state.sessionmaker() as s:
        o_row = await s.get(Order, UUID(str(oid)))
        assert o_row.status == "expired" and o_row.contact_name is None and o_row.contact_phone is None
        rows = list(await s.scalars(select(OrderItem).where(OrderItem.order_id == UUID(str(oid)))))
        assert all(r.original_filename == "" and r.settings and r.line_price for r in rows)  # FR-12.10
    assert any(a.action == "order_deleted" and a.actor_type == "system" for a in await audit_actions(app, oid))
    assert (await client.post(f"{API}/orders/lookup", json={"code": o["pickup_code"]})).status_code == 410
    assert (await status_of(client, app, oid, "ready_for_collection")).status_code == 410


async def test_collected_orders_also_expire(client, app):  # FR-4.5
    o = await submit_order(client)
    oid = o["order"]["order_id"]
    await client.post(f"{STAFF}/orders/{oid}/payments", headers={**auth(app), **idem()},
                      json={"method": "counter", "amount": o["order"]["pricing"]["total"]})
    for st in ("printing", "ready_for_collection", "collected"):
        await status_of(client, app, oid, st)
    async with app.state.sessionmaker() as s:
        (await s.get(Order, UUID(str(oid)))).retention_expires_at = utcnow() - timedelta(seconds=1)
        await s.commit()
        assert await OrderService(s, await app.state.config_provider.get(), app.state.storage).expire_due_orders() == 1
    assert order_files(app) == []


async def test_retention_change_affects_new_orders_only(client, app):  # AC-6.3
    cfg = await app.state.config_provider.get()
    first = await submit_order(client)
    cfg.retention.retention_hours = 72
    second = await submit_order(client)
    async with app.state.sessionmaker() as s:
        a, b = await s.get(Order, UUID(str(first["order"]["order_id"]))), await s.get(Order, UUID(str(second["order"]["order_id"])))
        assert round((a.retention_expires_at - a.created_at).total_seconds() / 3600) == 48
        assert round((b.retention_expires_at - b.created_at).total_seconds() / 3600) == 72
