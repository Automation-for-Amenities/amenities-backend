from uuid import UUID
import re
from datetime import timedelta

from sqlalchemy import func, select

from app.domains.administration.models import AuditLog
from app.domains.orders.drafts.models import Draft
from app.domains.orders.maintenance import sweep_orphans
from app.domains.orders.orders.models import Order
from app.domains.orders.drafts.service import DraftService
from app.shared.utils import utcnow
from tests.conftest import API, make_pdf, make_png, new_draft, order_files, staged_files, upload


async def test_health_and_config(client):  # G-01, G-02
    assert (await client.get("/api/v1/health")).json()["data"]["status"] == "ok"
    cfg = (await client.get(f"{API}/config")).json()["data"]
    assert "A4" in [p["code"] for p in cfg["print_options"]["paper_sizes"]]


async def test_per_file_settings_and_prices(client):  # AC-9.2, AC-9.4
    did, h = await new_draft(client)
    r1 = await upload(client, did, h, pages=12, name="report.pdf", settings={"copies": 2})
    assert r1.status_code == 201 and r1.json()["data"]["item"]["line_price"] == "48.00"
    r2 = await upload(client, did, h, pages=8, name="drawing.pdf", settings={
        "paper_size": "A3", "colour_mode": "colour", "sides": "single", "orientation": "landscape",
        "page_range": "1-5"})
    assert r2.json()["data"]["item"]["line_price"] == "150.00"
    assert r2.json()["data"]["pricing"]["total"] == "198.00"
    view = (await client.get(f"{API}/drafts/{did}", headers=h)).json()["data"]
    assert [i["settings"]["paper_size"] for i in view["items"]] == ["A4", "A3"]


async def test_defaults_override_apply_all(client):  # AC-9.3
    did, h = await new_draft(client)
    ids = [(await upload(client, did, h, name=f"f{i}.pdf")).json()["data"]["item"]["item_id"] for i in range(3)]
    d = (await client.put(f"{API}/drafts/{did}/default-settings", headers=h,
                          json={"settings": {"colour_mode": "colour"}})).json()["data"]
    assert all(i["settings"]["colour_mode"] == "colour" and not i["overridden"] for i in d["items"])
    r = await client.put(f"{API}/drafts/{did}/files/{ids[1]}/settings", headers=h,
                         json={"settings": {"paper_size": "A3", "copies": 3}})
    assert r.json()["data"]["item"]["overridden"] is True
    items = (await client.get(f"{API}/drafts/{did}", headers=h)).json()["data"]["items"]
    assert [i["overridden"] for i in items] == [False, True, False]
    await client.put(f"{API}/drafts/{did}/files/{ids[2]}/settings", headers=h, json={"settings": {"copies": 5}})
    body = {"source_item_id": ids[1], "target_item_ids": "all"}
    r = await client.post(f"{API}/drafts/{did}/apply-settings", headers=h, json=body)
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONFIRMATION_REQUIRED"
    r = await client.post(f"{API}/drafts/{did}/apply-settings", headers=h, json={**body, "confirm_overwrite": True})
    assert r.status_code == 200
    assert len({str(i["settings"]) for i in r.json()["data"]["items"]}) == 1


async def test_invalid_settings_rejected(client):  # AC-9.5
    did, h = await new_draft(client)
    item = (await upload(client, did, h, pages=4)).json()["data"]["item"]["item_id"]
    for bad, field in [({"page_range": "1-9"}, "page_range"), ({"paper_size": "Letter"}, "paper_size"),
                       ({"copies": 101}, "copies"), ({"copies": 0}, "copies"), ({"sides": "weird"}, "sides")]:
        r = await client.put(f"{API}/drafts/{did}/files/{item}/settings", headers=h, json={"settings": bad})
        assert r.status_code == 422, bad
        assert any(d["field"].endswith(field) for d in r.json()["error"]["details"])
    r = await upload(client, did, h, settings={"page_range": "1-99"})
    assert r.status_code == 422


async def test_upload_validation(client):
    did, h = await new_draft(client)
    assert (await upload(client, did, h, pdf=b"MZ not a document")).status_code == 415
    assert (await upload(client, did, h, pdf=b"%PDF-1.4 garbage")).status_code == 415
    assert (await upload(client, did, h, name="../../x.pdf")).json()["data"]["item"]["original_filename"] == "x.pdf"


async def test_draft_token_required(client):  # AC-9.10 (rate-limit part paused)
    did, h = await new_draft(client)
    assert (await client.get(f"{API}/drafts/{did}")).status_code == 401
    assert (await client.get(f"{API}/drafts/{did}", headers={"X-Draft-Token": "nope"})).status_code == 403
    assert (await client.get(f"{API}/drafts/drf_unknown", headers=h)).status_code == 404


async def test_failed_token_attempts_audited(client, app):  # FR-10
    did, _ = await new_draft(client)
    await client.get(f"{API}/drafts/{did}", headers={"X-Draft-Token": "nope"})
    async with app.state.sessionmaker() as s:
        assert await s.scalar(select(func.count()).select_from(AuditLog)
                              .where(AuditLog.action == "draft_token_failed")) == 1


async def test_submit_atomic_and_once(client, app):  # AC-1.1, AC-9.1, AC-9.11
    did, h = await new_draft(client)
    for i in range(3):
        await upload(client, did, h, name=f"f{i}.pdf")
    r = await client.post(f"{API}/drafts/{did}/submit", headers=h,
                          json={"contact": {"name": "Ravi", "phone": "+91 98765-43210"}, "payment_method": "counter"})
    assert r.status_code == 201, r.text
    d = r.json()["data"]
    assert re.fullmatch(r"[A-Z0-9]{4}(-[A-Z0-9]{4}){2}", d["pickup_code"])
    assert d["order"]["status"] == "awaiting_payment" and len(d["order"]["items"]) == 3
    assert staged_files(app) == [] and len(order_files(app)) == 3
    again = await client.post(f"{API}/drafts/{did}/submit", headers=h, json={"payment_method": "counter"})
    assert again.status_code == 410
    async with app.state.sessionmaker() as s:
        assert await s.scalar(select(func.count()).select_from(Order)) == 1
        assert await s.scalar(select(func.count()).select_from(Draft)) == 0
        log = await s.scalar(select(AuditLog).where(AuditLog.action == "order_submitted"))
        assert log.details["file_count"] == 3 and len(log.details["settings_snapshot"]) == 3


async def test_submit_failure_leaves_no_partial_order(client, app, monkeypatch):  # AC-9.11
    did, h = await new_draft(client)
    for i in range(3):
        await upload(client, did, h, name=f"f{i}.pdf")
    storage, orig, calls = app.state.storage, app.state.storage.promote, {"n": 0}

    async def flaky(sid):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("disk error")
        await orig(sid)

    monkeypatch.setattr(storage, "promote", flaky)
    r = await client.post(f"{API}/drafts/{did}/submit", headers=h, json={"payment_method": "counter"})
    assert r.status_code == 500
    assert len(staged_files(app)) == 3 and order_files(app) == []
    async with app.state.sessionmaker() as s:
        assert await s.scalar(select(func.count()).select_from(Order)) == 0
    assert (await client.get(f"{API}/drafts/{did}", headers=h)).status_code == 200


async def test_empty_submit_rejected(client):
    did, h = await new_draft(client)
    assert (await client.post(f"{API}/drafts/{did}/submit", headers=h, json={})).status_code == 422


async def test_draft_expiry_deletes_files(client, app):  # AC-9.9
    did, h = await new_draft(client)
    await upload(client, did, h)
    assert len(staged_files(app)) == 1
    async with app.state.sessionmaker() as s:
        (await s.get(Draft, UUID(str(did)))).expires_at = utcnow() - timedelta(seconds=1)
        await s.commit()
    assert (await client.get(f"{API}/drafts/{did}", headers=h)).status_code == 410
    assert staged_files(app) == []
    assert (await client.get(f"{API}/drafts/{did}", headers=h)).status_code == 410


async def test_sweeper_purges_expired(client, app):  # AC-9.9, AC-4.2 (drafts)
    did, h = await new_draft(client)
    await upload(client, did, h)
    async with app.state.sessionmaker() as s:
        (await s.get(Draft, UUID(str(did)))).expires_at = utcnow() - timedelta(seconds=1)
        await s.commit()
        svc = DraftService(s, await app.state.config_provider.get(), app.state.storage)
        assert await svc.purge_expired() == 1
    assert staged_files(app) == []


async def test_extension_capped_by_absolute_lifetime(client, app):  # AC-9.9
    did, h = await new_draft(client)
    cap = utcnow() + timedelta(seconds=30)
    async with app.state.sessionmaker() as s:
        (await s.get(Draft, UUID(str(did)))).absolute_expires_at = cap
        await s.commit()
    assert (await client.get(f"{API}/drafts/{did}", headers=h)).status_code == 200
    async with app.state.sessionmaker() as s:
        assert (await s.get(Draft, UUID(str(did)))).expires_at <= cap


async def test_staging_limits(client, app):  # AC-9.13
    cfg = await app.state.config_provider.get()
    cfg.drafts.max_staged_bytes = 1000
    did, h = await new_draft(client)
    assert (await upload(client, did, h, pdf=make_png(600), name="a.png")).status_code == 201
    assert (await upload(client, did, h, pdf=make_png(600), name="b.png")).status_code == 413
    assert len(staged_files(app)) == 1
    cfg.upload_limits.max_file_size_mb = 0
    assert (await upload(client, did, h, pdf=make_png(10), name="c.png")).status_code == 413
    cfg.drafts.max_drafts_per_ip = 2
    await new_draft(client)
    assert (await client.post(f"{API}/drafts")).status_code == 429


async def test_draft_config_change_applies_to_new_drafts_only(client, app):  # AC-9.12
    cfg = await app.state.config_provider.get()
    did1, h1 = await new_draft(client)
    cfg.drafts.inactivity_ttl_minutes = 5
    did2, h2 = await new_draft(client)
    async with app.state.sessionmaker() as s:
        d1, d2 = await s.get(Draft, UUID(str(did1))), await s.get(Draft, UUID(str(did2)))
        assert d1.ttl_seconds == 7200 and d2.ttl_seconds == 300


async def test_orphan_sweep(client, app):  # AC-9.14
    did, h = await new_draft(client)
    await upload(client, did, h)
    root = app.state.settings.UPLOAD_PATH
    (root / "staging" / ("a" * 32)).write_bytes(b"x")
    (root / "orders" / ("b" * 32)).write_bytes(b"x")
    async with app.state.sessionmaker() as s:
        assert await sweep_orphans(s, app.state.storage, grace_seconds=3600) == 0  # still inside the grace window
        assert await sweep_orphans(s, app.state.storage, grace_seconds=0) == 2
    assert len(staged_files(app)) == 1 and order_files(app) == []


async def test_remove_and_reorder(client, app):
    did, h = await new_draft(client)
    a = (await upload(client, did, h, name="a.pdf")).json()["data"]["item"]["item_id"]
    b = (await upload(client, did, h, name="b.pdf")).json()["data"]["item"]["item_id"]
    r = await client.put(f"{API}/drafts/{did}/reorder", headers=h, json={"item_ids": [b, a]})
    assert [i["item_id"] for i in r.json()["data"]["items"]] == [b, a]
    assert (await client.put(f"{API}/drafts/{did}/reorder", headers=h, json={"item_ids": [a]})).status_code == 422
    assert (await client.delete(f"{API}/drafts/{did}/files/{a}", headers=h)).status_code == 200
    assert len(staged_files(app)) == 1


async def test_docx_requires_confirmed_page_count(client):
    import io, zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<x/>"); z.writestr("word/document.xml", "<x/>")
    did, h = await new_draft(client)
    r = await client.post(f"{API}/drafts/{did}/files", headers=h, files={"file": ("a.docx", buf.getvalue())})
    assert r.status_code == 422 and r.json()["error"]["details"][0]["field"] == "page_count"
    r = await client.post(f"{API}/drafts/{did}/files", headers=h, files={"file": ("a.docx", buf.getvalue())},
                          data={"page_count": "7"})
    assert r.status_code == 201 and r.json()["data"]["item"]["page_count_source"] == "customer_confirmed"
