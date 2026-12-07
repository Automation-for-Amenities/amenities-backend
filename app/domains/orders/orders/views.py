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
    return {"item_id": it.id, "position": it.position, "original_filename": it.original_filename,
            "page_count": it.page_count, "page_count_source": it.page_count_source,
            "settings": it.settings, "line_price": money(it.line_price),
            "printed": bool(it.printed)}


def order_view(order: Order, items: list[OrderItem]) -> dict:
    return {"order_id": order.id, "status": order.status, "payment_status": order.payment_status,
            "created_at": iso(order.created_at), "retention_expires_at": iso(order.retention_expires_at),
            "items": [item_view(i) for i in items],
            "pricing": {"currency": order.currency, "total": money(order.total)}}


def payment_view(p: Payment) -> dict:
    return {"payment_id": p.id, "method": p.method, "amount": money(p.amount), "reference": p.reference,
            "recorded_at": iso(p.recorded_at)}


def staff_order_view(order: Order, items: list[OrderItem], payment: Payment | None) -> dict:
    v = order_view(order, items)
    v.update(contact={"name": order.contact_name, "phone": order.contact_phone},
             owner_user_id=order.owner_user_id, payment_method=order.payment_method,
             payment=payment_view(payment) if payment else None)
    return v
