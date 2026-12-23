"""Order lookup, payment, status, printing progress, search, downloads and retention (FR-2..FR-5, FR-10)."""

import asyncio
import tempfile
import zipfile
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config_schema import SystemConfig
from app.domains.administration.audit import record_audit
from app.domains.orders.orders.models import Order, OrderItem, Payment
from app.domains.orders.orders.state_machine import ALLOWED, STAFF_TARGETS
from app.domains.orders.orders.views import history_list_item, staff_order_view
from app.infrastructure.storage.local import LocalFileStorage
from app.shared.enums import (
    ActorType,
    AuditAction,
    CodeStatus,
    OrderStatus,
    PaymentMethod,
    PaymentStatus,
)
from app.shared.exceptions import AppError, FieldError, validation_error
from app.shared.rate_limit import FailureLimiter
from app.shared.responses import iso, money
from app.shared.utils import (
    generate_pickup_code,
    new_uuid,
    normalize_pickup_code,
    parse_uuid,
    utcnow,
)

EXPIRED_MSG = "This order has expired and is no longer available."


def _like(value: str) -> str:
    """Escape SQL LIKE wildcards so search terms are treated as literal text."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _page_metadata(page: int, page_size: int, total: int) -> dict:
    return {
        "page": page,
        "page_size": page_size,
        "total_items": total,
        "total_pages": max(1, -(-total // page_size)),
    }


class OrderService:
    def __init__(
        self,
        session: AsyncSession,
        config: SystemConfig,
        storage: LocalFileStorage,
        limiter: FailureLimiter | None = None,
    ) -> None:
        self.session, self.config, self.storage, self.limiter = (
            session,
            config,
            storage,
            limiter,
        )

    # ------------------------------------------------------------------ loading
    async def _items(self, order_id: str) -> list[OrderItem]:
        return list(
            await self.session.scalars(
                select(OrderItem)
                .where(OrderItem.order_id == order_id)
                .order_by(OrderItem.position)
            )
        )

    async def _item_counts(self, orders: list[Order]) -> dict[str, int]:
        """Return file counts for a page of orders using one grouped query."""
        if not orders:
            return {}

        result = await self.session.execute(
            select(OrderItem.order_id, func.count())
            .where(OrderItem.order_id.in_([order.id for order in orders]))
            .group_by(OrderItem.order_id)
        )
        return {order_id: count for order_id, count in result}

    @staticmethod
    def _ensure_active(order: Order) -> None:
        """Past its retention expiry an order is gone to every caller, even before the sweeper has
        removed the files (AC-4.1, AC-4.3)."""
        if (
            order.status == OrderStatus.EXPIRED
            or order.retention_expires_at <= utcnow()
        ):
            raise AppError(410, "ORDER_EXPIRED", EXPIRED_MSG)

    async def get_active(self, order_id: str | UUID) -> tuple[Order, list[OrderItem]]:
        try:
            oid = parse_uuid(order_id)
        except ValueError:
            raise AppError(404, "NOT_FOUND", "Order not found.")
        order = await self.session.get(Order, oid)
        if order is None:
            raise AppError(404, "NOT_FOUND", "Order not found.")
        self._ensure_active(order)
        return order, await self._items(order.id)

    async def _lock(self, order: Order) -> None:
        await self.session.refresh(order, with_for_update=True)
        self._ensure_active(order)

    async def latest_payment(self, order_id: str) -> Payment | None:
        return await self.session.scalar(
            select(Payment)
            .where(Payment.order_id == order_id)
            .order_by(Payment.recorded_at.desc())
            .limit(1)
        )

    async def staff_detail(self, order: Order, items: list[OrderItem]) -> dict:
        return staff_order_view(order, items, await self.latest_payment(order.id))

    # ------------------------------------------------------------------ lookups (FR-2, AC-7.1)
    def _check_blocked(self, ip: str) -> None:
        wait = self.limiter.retry_after(ip) if self.limiter else None
        if wait:
            raise AppError(
                429,
                "RATE_LIMITED",
                "Too many failed attempts.",
                headers={"Retry-After": str(wait)},
            )

    async def _miss(
        self, ip: str, kind: str, actor_type: ActorType, actor_id: str | None
    ) -> None:
        if self.limiter:
            self.limiter.record(ip)
        # The submitted value is deliberately not logged.
        record_audit(
            self.session,
            AuditAction.CODE_LOOKUP_FAILED,
            actor_type=actor_type,
            actor_user_id=actor_id,
            details={"kind": kind},
            client_ip=ip,
        )
        await self.session.commit()
        raise AppError(
            404, "NOT_FOUND", "Order not found."
        )  # identical for unknown/malformed/revoked

    async def lookup_by_code(
        self,
        raw: str,
        ip: str,
        actor_type: ActorType = ActorType.GUEST,
        actor_id: str | None = None,
    ) -> tuple[Order, list[OrderItem]]:
        self._check_blocked(ip)
        code = normalize_pickup_code(raw)
        order = None
        if code:
            order = await self.session.scalar(
                select(Order).where(
                    Order.pickup_code == code, Order.code_status == "active"
                )
            )
        if order is None:
            await self._miss(ip, "code", actor_type, actor_id)
        self._ensure_active(order)
        record_audit(
            self.session,
            AuditAction.CODE_ACCESSED,
            actor_type=actor_type,
            actor_user_id=actor_id,
            order_id=order.id,
            client_ip=ip,
        )
        await self.session.commit()
        return order, await self._items(order.id)

    async def get_by_status_token(
        self, token: str, ip: str
    ) -> tuple[Order, list[OrderItem]]:
        self._check_blocked(ip)
        order = await self.session.scalar(
            select(Order).where(Order.status_token == token)
        )
        if order is None:
            await self._miss(ip, "status", ActorType.GUEST, None)
        self._ensure_active(order)
        return order, await self._items(order.id)

    # ------------------------------------------------------------------ payment (FR-11.8, FR-4.3)
    async def record_payment(
        self,
        order: Order,
        *,
        method: PaymentMethod,
        amount: Decimal,
        reference: str | None,
        idempotency_key: str,
        actor_type: ActorType,
        actor_id: str | None,
        ip: str,
    ) -> tuple[Payment, Order]:
        await self._lock(order)
        existing = await self.session.scalar(
            select(Payment).where(
                Payment.order_id == order.id, Payment.idempotency_key == idempotency_key
            )
        )
        if existing:  # safe retry: same answer, nothing new written
            return existing, order
        if order.payment_status == PaymentStatus.PAID:
            raise AppError(409, "CONFLICT", "This order is already paid.")
        if amount.quantize(Decimal("0.01")) != order.total:
            raise validation_error(
                [
                    FieldError(
                        "amount",
                        f"Amount must equal the order total ({money(order.total)}).",
                    )
                ]
            )
        now = utcnow()
        payment = Payment(
            id=new_uuid(),
            order_id=order.id,
            method=method.value,
            amount=order.total,
            reference=reference,
            idempotency_key=idempotency_key,
            recorded_by=(UUID(str(actor_id)) if actor_id else None),
            recorded_at=now,
        )
        self.session.add(payment)
        order.payment_status = PaymentStatus.PAID.value
        record_audit(
            self.session,
            AuditAction.PAYMENT_RECORDED,
            actor_type=actor_type,
            actor_user_id=actor_id,
            order_id=order.id,
            client_ip=ip,
            details={
                "payment_id": str(payment.id),
                "method": method.value,
                "amount": money(order.total),
            },
        )
        if (
            order.status == OrderStatus.AWAITING_PAYMENT
        ):  # from Printing onward only the payment state changes
            order.status = OrderStatus.PAID.value
            record_audit(
                self.session,
                AuditAction.STATUS_CHANGED,
                actor_type=actor_type,
                actor_user_id=actor_id,
                order_id=order.id,
                client_ip=ip,
                details={
                    "from": OrderStatus.AWAITING_PAYMENT.value,
                    "to": OrderStatus.PAID.value,
                },
            )
        order.updated_at = now
        await self.session.commit()
        return payment, order

    # ------------------------------------------------------------------ status (FR-4.2, AC-1.4, AC-1.5)
    async def transition(
        self,
        order: Order,
        target: OrderStatus,
        *,
        actor_type: ActorType,
        actor_id: str | None,
        ip: str,
        note: str | None = None,
        reason: str | None = None,
        override: bool = False,
    ) -> tuple[str, Order]:
        await self._lock(order)
        prev = order.status
        if target not in STAFF_TARGETS or target not in ALLOWED[OrderStatus(prev)]:
            raise AppError(
                409,
                "INVALID_TRANSITION",
                f"An order cannot move from '{prev}' to '{target.value}'.",
            )
        if (
            target == OrderStatus.COLLECTED
            and order.payment_status != PaymentStatus.PAID
        ):
            if not override:
                raise AppError(
                    409, "CONFLICT", "Payment must be recorded before collection."
                )
            if not reason:
                raise validation_error(
                    [FieldError("reason", "A reason is required to override payment.")]
                )
        order.status, order.updated_at = target.value, utcnow()
        details = {
            "from": prev,
            "to": target.value,
            "note": note,
            "reason": reason,
            "override": override,
        }
        record_audit(
            self.session,
            AuditAction.STATUS_CHANGED,
            actor_type=actor_type,
            actor_user_id=actor_id,
            order_id=order.id,
            client_ip=ip,
            details=details,
        )
        if override:
            record_audit(
                self.session,
                AuditAction.ADMIN_ACTION,
                actor_type=actor_type,
                actor_user_id=actor_id,
                order_id=order.id,
                client_ip=ip,
                details={"action": "status_override", **details},
            )
        await self.session.commit()
        return prev, order

    async def mark_printed(
        self,
        order: Order,
        item_id: str,
        printed: bool,
        *,
        actor_type: ActorType,
        actor_id: str | None,
        ip: str,
    ) -> dict:
        await self._lock(order)
        if order.status != OrderStatus.PRINTING:
            raise AppError(
                409,
                "CONFLICT",
                "Files can only be marked printed while the order is Printing.",
            )
        try:
            item = await self.session.get(OrderItem, parse_uuid(item_id))
        except ValueError:
            item = None
        if item is None or item.order_id != order.id:
            raise AppError(404, "NOT_FOUND", "File not found in this order.")
        item.printed = printed
        item.printed_at = utcnow() if printed else None
        if printed:
            record_audit(
                self.session,
                AuditAction.FILE_PRINTED,
                actor_type=actor_type,
                actor_user_id=actor_id,
                order_id=order.id,
                client_ip=ip,
                details={"item_id": str(item.id)},
            )
        await self.session.flush()
        all_printed = all(i.printed for i in await self._items(order.id))
        await self.session.commit()
        return {
            "item_id": str(item.id),
            "printed": item.printed,
            "printed_at": iso(item.printed_at) if item.printed_at else None,
            "all_items_printed": all_printed,
            "suggested_next_status": OrderStatus.READY_FOR_COLLECTION.value
            if all_printed
            else None,
        }

    # ------------------------------------------------------------------ account-holder history (FR-7, AC-5.2)
    async def list_for_owner(
        self,
        owner_user_id: str | UUID,
        *,
        status: OrderStatus | None,
        page: int,
        page_size: int,
    ):
        """Paginated My Orders for the authenticated account holder (H-01). Includes expired rows."""
        oid = (
            owner_user_id
            if isinstance(owner_user_id, UUID)
            else UUID(str(owner_user_id))
        )
        q = select(Order).where(Order.owner_user_id == oid)
        if status:
            q = q.where(Order.status == status.value)
        total = (
            await self.session.scalar(select(func.count()).select_from(q.subquery()))
            or 0
        )
        orders = list(
            await self.session.scalars(
                q.order_by(Order.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        print(orders)
        counts = await self._item_counts(orders)
        rows = [history_list_item(order, counts.get(order.id, 0)) for order in orders]
        return rows, _page_metadata(page, page_size, total)

    async def get_owned(
        self, owner_user_id: str | UUID, order_id: str | UUID
    ) -> tuple[Order, list[OrderItem]]:
        """Return an active order only when it belongs to the supplied account."""
        order = await self._owned_active_order(owner_user_id, order_id)
        return order, await self._items(order.id)

        # ------------------------------------------------------------------ staff search (FR-3, AC-3.1)

    async def search(
        self,
        *,
        code: str | None,
        phone: str | None,
        name: str | None,
        created_from: datetime | None,
        created_to: datetime | None,
        status: OrderStatus | None,
        page: int,
        page_size: int,
    ):
        q = select(Order)
        if code:
            norm = normalize_pickup_code(code)
            if norm is None:
                raise validation_error(
                    [FieldError("code", "Invalid pickup code format.")]
                )
            q = q.where(Order.pickup_code == norm)
        if phone:
            q = q.where(Order.contact_phone.ilike(f"%{_like(phone)}%", escape="\\"))
        if name:
            q = q.where(Order.contact_name.ilike(f"%{_like(name)}%", escape="\\"))
        if created_from:
            q = q.where(Order.created_at >= created_from)
        if created_to:
            q = q.where(Order.created_at <= created_to)
        if status:
            q = q.where(Order.status == status.value)
        total = (
            await self.session.scalar(select(func.count()).select_from(q.subquery()))
            or 0
        )
        orders = list(
            await self.session.scalars(
                q.order_by(Order.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        counts = await self._item_counts(orders)
        rows = [
            {
                "order_id": str(order.id),
                "status": order.status,
                "payment_status": order.payment_status,
                "contact_name": order.contact_name,
                "contact_phone": order.contact_phone,
                "item_count": counts.get(order.id, 0),
                "total": money(order.total),
                "created_at": iso(order.created_at),
                "retention_expires_at": iso(order.retention_expires_at),
            }
            for order in orders
        ]
        return rows, _page_metadata(page, page_size, total)

    # ------------------------------------------------------------------ file access (NFR-3, AC-7.2)
    async def file_for_download(
        self,
        order: Order,
        items: list[OrderItem],
        item_id: str,
        *,
        actor_type: ActorType,
        actor_id: str | None,
        ip: str,
    ) -> tuple[Path, OrderItem]:
        item = next((i for i in items if str(i.id) == str(item_id)), None)
        if item is None:
            raise AppError(404, "NOT_FOUND", "File not found in this order.")
        path = self.storage.path(item.storage_id)
        if not path.is_file():
            raise AppError(404, "NOT_FOUND", "File is no longer available.")
        record_audit(
            self.session,
            AuditAction.FILE_DOWNLOADED,
            actor_type=actor_type,
            actor_user_id=actor_id,
            order_id=order.id,
            client_ip=ip,
            details={"item_id": str(item.id)},
        )
        await self.session.commit()
        return path, item

    async def build_archive(
        self,
        order: Order,
        items: list[OrderItem],
        *,
        actor_type: ActorType,
        actor_id: str | None,
        ip: str,
    ):
        def _build():
            tmp = tempfile.TemporaryFile()
            try:
                with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:
                    for it in items:
                        z.write(
                            self.storage.path(it.storage_id),
                            arcname=f"{it.position:02d}_{it.original_filename}",
                        )
            except FileNotFoundError:
                tmp.close()
                raise
            size = tmp.tell()
            tmp.seek(0)
            return tmp, size

        try:
            tmp, size = await asyncio.to_thread(_build)
        except FileNotFoundError:
            raise AppError(
                404, "NOT_FOUND", "A file of this order is no longer available."
            )
        record_audit(
            self.session,
            AuditAction.FILE_DOWNLOADED,
            actor_type=actor_type,
            actor_user_id=actor_id,
            order_id=order.id,
            client_ip=ip,
            details={"archive": True, "file_count": len(items)},
        )
        await self.session.commit()
        return tmp, size

    # ------------------------------------------------------------------ code regenerate / revoke (H-03, H-04 | FR-7, AC-5.3)
    async def _owned_active_order(
        self, owner_user_id: str | UUID, order_id: str | UUID
    ) -> Order:
        """Load order owned by the account holder; 404 if missing/not owned, 410 if expired."""
        oid = parse_uuid(owner_user_id)
        try:
            order_uuid = parse_uuid(order_id)
        except ValueError:
            raise AppError(404, "NOT_FOUND", "Order not found.")
        order = await self.session.get(Order, order_uuid)
        if order is None or order.owner_user_id != oid:
            raise AppError(404, "NOT_FOUND", "Order not found.")
        self._ensure_active(order)
        return order

    async def regenerate_code(
        self,
        owner_user_id: str | UUID,
        order_id: str | UUID,
        *,
        client_ip: str | None = None,
    ) -> dict:
        """H-03: issue a new high-entropy pickup code; the previous code stops working immediately."""
        order = await self._owned_active_order(owner_user_id, order_id)
        code = generate_pickup_code()
        while await self.session.scalar(
            select(func.count()).select_from(Order).where(Order.pickup_code == code)
        ):
            code = generate_pickup_code()

        previous = order.pickup_code
        order.pickup_code = code
        order.code_status = CodeStatus.ACTIVE.value
        order.updated_at = utcnow()
        record_audit(
            self.session,
            AuditAction.CODE_REGENERATED,
            actor_type=ActorType.ACCOUNT_HOLDER,
            actor_user_id=owner_user_id,
            order_id=order.id,
            client_ip=client_ip,
            details={"previous_code_prefix": previous[:4] if previous else None},
        )
        await self.session.commit()
        return {
            "order_id": str(order.id),
            "pickup_code": code,
            "previous_code_invalidated": True,
        }

    async def revoke_code(
        self,
        owner_user_id: str | UUID,
        order_id: str | UUID,
        *,
        client_ip: str | None = None,
    ) -> dict:
        """H-04: invalidate the pickup code without issuing a replacement (AC-5.3)."""
        order = await self._owned_active_order(owner_user_id, order_id)
        if order.code_status == CodeStatus.REVOKED.value:
            raise AppError(409, "ALREADY_REVOKED", "Pickup code is already revoked.")

        order.code_status = CodeStatus.REVOKED.value
        order.updated_at = utcnow()
        record_audit(
            self.session,
            AuditAction.CODE_REVOKED,
            actor_type=ActorType.ACCOUNT_HOLDER,
            actor_user_id=owner_user_id,
            order_id=order.id,
            client_ip=client_ip,
            details={},
        )
        await self.session.commit()
        return {"order_id": str(order.id), "code_status": CodeStatus.REVOKED.value}

    # ------------------------------------------------------------------ retention (FR-5, FR-4.5, FR-12.10)
    async def expire_due_orders(self, batch: int = 100) -> int:
        """Real deletion: unlink every file, then mark Expired and anonymise. Pickup code and status
        token are kept so lookups can answer 'expired' (AC-4.3). Settings and prices stay for reports."""
        now = utcnow()
        due = list(
            await self.session.scalars(
                select(Order)
                .where(
                    Order.status != OrderStatus.EXPIRED.value,
                    Order.retention_expires_at <= now,
                )
                .limit(batch)
            )
        )
        for order in due:
            items = await self._items(order.id)
            for it in items:
                await self.storage.delete("orders", it.storage_id)
                it.original_filename = ""
            prev = order.status
            order.status, order.updated_at = OrderStatus.EXPIRED.value, now
            order.contact_name = order.contact_phone = order.recovery_pin_hash = None
            record_audit(
                self.session,
                AuditAction.ORDER_DELETED,
                actor_type=ActorType.SYSTEM,
                order_id=order.id,
                details={"file_count": len(items), "previous_status": prev},
            )
            await (
                self.session.commit()
            )  # per order, so one failure never blocks the rest
        return len(due)
