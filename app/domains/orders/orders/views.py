"""Single place that shapes orders for the API, so settings render identically on the confirmation,
status and staff views (FR-12.7, AC-9.2)."""
from app.domains.orders.orders.models import Order, OrderItem, Payment
from app.shared.responses import iso, money

MEDIA_TYPES = {
    "pdf": "application/pdf", "jpg": "image/jpeg", "png": "image/png", "gif": "image/gif",
    "bmp": "image/bmp", "webp": "image/webp", "rtf": "application/rtf", "txt": "text/plain",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "odt": "application/vnd.oasis.opendocument.text", "ods": "application/vnd.oasis.opendocument.spreadsheet",
    "odp": "application/vnd.oasis.opendocument.presentation", "doc": "application/msword",
    "xls": "application/vnd.ms-excel", "ppt": "application/vnd.ms-powerpoint"}


def item_view(it: OrderItem) -> dict:
    return {"item_id": str(it.id), "position": it.position, "original_filename": it.original_filename,
            "page_count": it.page_count, "page_count_source": it.page_count_source,
            "settings": it.settings, "line_price": money(it.line_price),
            "printed": bool(it.printed)}


def order_view(order: Order, items: list[OrderItem]) -> dict:
    return {"order_id": str(order.id), "status": order.status, "payment_status": order.payment_status,
            "created_at": iso(order.created_at), "retention_expires_at": iso(order.retention_expires_at),
            "items": [item_view(i) for i in items],
            "pricing": {"currency": order.currency, "total": money(order.total)}}


def payment_view(p: Payment) -> dict:
    return {"payment_id": str(p.id), "method": p.method, "amount": money(p.amount), "reference": p.reference,
            "recorded_at": iso(p.recorded_at)}


def staff_order_view(order: Order, items: list[OrderItem], payment: Payment | None) -> dict:
    v = order_view(order, items)
    v.update(contact={"name": order.contact_name, "phone": order.contact_phone},
             owner_user_id=str(order.owner_user_id) if order.owner_user_id else None, payment_method=order.payment_method,
             payment=payment_view(payment) if payment else None)
    return v


def history_list_item(order: Order, item_count: int) -> dict:
    """H-01 row: persistent history for the account holder (FR-7, AC-5.2)."""
    return {
        "order_id": str(order.id),
        "status": order.status,
        "payment_status": order.payment_status,
        "contact_name": order.contact_name,
        "contact_phone": order.contact_phone,
        "item_count": item_count,
        "total": money(order.total),
        "created_at": iso(order.created_at),
        "retention_expires_at": iso(order.retention_expires_at),
        "pickup_code": order.pickup_code if order.code_status == "active" else None,
        "code_status": order.code_status,
    }


def owner_order_view(order: Order, items: list[OrderItem]) -> dict:
    """H-02 detail for the owning account holder (FR-7, FR-12.7)."""
    v = order_view(order, items)
    v.update(
        contact={"name": order.contact_name, "phone": order.contact_phone},
        payment_method=order.payment_method,
        pickup_code=order.pickup_code if order.code_status == "active" else None,
        code_status=order.code_status,
        status_token=order.status_token,
        status_url=f"/status/{order.status_token}",
    )
    return v
