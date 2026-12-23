"""Admin use cases (FR-8). Every change is audited in the same transaction (FR-10)."""

import secrets
import shutil
import string
from datetime import datetime, timedelta

from pydantic import ValidationError
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError

from app.core.config_schema import SystemConfig
from app.domains.administration.audit import record_audit
from app.domains.administration.models import AuditLog, SystemConfigRow
from app.domains.administration.seed import ALIASES
from app.domains.identity.models import RefreshToken, User
from app.domains.identity.security import hash_password
from app.domains.orders.orders.models import Order
from app.infrastructure.document_processing.inspector import SUPPORTED_TYPES
from app.shared.enums import ActorType, AuditAction, OrderStatus
from app.shared.exceptions import AppError, FieldError, validation_error
from app.shared.responses import iso, money
from app.shared.utils import new_uuid, parse_uuid, utcnow


def user_view(u: User) -> dict:
    return {
        "user_id": str(u.id),
        "full_name": u.full_name,
        "roll_no": u.roll_no,
        "phone": u.phone,
        "email": u.email,
        "role": u.role,
        "is_active": u.is_active,
        "created_at": iso(u.created_at),
    }


def _invalid(field: str, message: str) -> AppError:
    return validation_error([FieldError(field, message)])


class AdminService:
    def __init__(self, session, who, ip: str | None) -> None:
        self.session, self.who, self.ip = session, who, ip

    def _audit(self, what: str, order_id=None, **details) -> None:
        record_audit(
            self.session,
            AuditAction.ADMIN_ACTION,
            actor_type=ActorType.ADMINISTRATOR,
            actor_user_id=self.who.user_id,
            order_id=order_id,
            details={"operation": what, **details},
            client_ip=self.ip,
        )

    async def _page(self, q, page: int, size: int):
        total = await self.session.scalar(
            select(func.count()).select_from(q.order_by(None).subquery())
        )
        rows = (
            await self.session.scalars(q.limit(size).offset((page - 1) * size))
        ).all()
        return rows, {"page": page, "page_size": size, "total": total}

    # ---- users (AC-6.1)
    async def user(self, user_id: str) -> User:
        try:
            found = await self.session.get(User, parse_uuid(user_id))
        except ValueError:
            found = None
        if not found:
            raise AppError(404, "NOT_FOUND", "User not found.")
        return found

    async def users(self, role, active, page, size):
        q = select(User).order_by(User.created_at.desc())
        if role:
            q = q.where(User.role == role)
        if active is not None:
            q = q.where(User.is_active.is_(active))
        return await self._page(q, page, size)

    async def create_user(self, data: dict) -> User:
        now = utcnow()
        password = data.pop("password")
        user = User(
            id=new_uuid(),
            password_hash=hash_password(password),
            is_active=True,
            token_version=0,
            created_at=now,
            updated_at=now,
            **data,
        )
        self.session.add(user)
        self._audit("user_created", user_id=str(user.id), role=str(user.role))
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise AppError(
                409, "CONFLICT", "An account with these identifiers already exists."
            )
        return user

    async def _revoke_sessions(self, user: User) -> None:
        user.token_version += 1
        user.updated_at = utcnow()
        await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )

    async def update_user(self, user_id: str, changes: dict) -> User:
        user = await self.user(user_id)
        if str(user.id) == self.who.user_id and (
            changes.get("is_active") is False
            or changes.get("role") not in (None, user.role)
        ):
            raise AppError(
                409, "CONFLICT", "You cannot disable or demote your own account."
            )
        for key, value in changes.items():
            setattr(user, key, value)
        await self._revoke_sessions(user)  # takes effect immediately
        self._audit(
            "user_updated",
            user_id=str(user.id),
            changes={k: str(v) for k, v in changes.items()},
        )
        await self.session.commit()
        return user

    async def reset_password(
        self,
        user_id: str,
        password: str | None = None,
    ) -> str:
        if password is None:
            alphabet = string.ascii_letters + string.digits
            password = "".join(secrets.choice(alphabet) for _ in range(8))

        user = await self.user(user_id)
        user.password_hash = hash_password(password)

        await self._revoke_sessions(user)
        self._audit("password_reset", user_id=str(user.id))

        await self.session.commit()

        return password

    # ---- retention override (AC-6.2)
    async def extend_retention(
        self, order_id: str, expires_at: datetime, reason: str
    ) -> Order:
        try:
            oid = parse_uuid(order_id)
        except ValueError:
            raise AppError(404, "NOT_FOUND", "Order not found.")
        order = await self.session.get(Order, oid, with_for_update=True)
        if not order:
            raise AppError(404, "NOT_FOUND", "Order not found.")
        if (
            order.status == OrderStatus.EXPIRED
            or order.retention_expires_at <= utcnow()
        ):
            raise AppError(410, "ORDER_EXPIRED", "Order expired / no longer available.")
        if expires_at.tzinfo is None or not (
            order.retention_expires_at < expires_at <= utcnow() + timedelta(days=30)
        ):
            raise _invalid(
                "expires_at",
                "Must include a timezone, be later than now's expiry, within 30 days.",
            )
        old, order.retention_expires_at, order.updated_at = (
            order.retention_expires_at,
            expires_at,
            utcnow(),
        )
        self._audit(
            "retention_extended",
            order.id,
            previous=iso(old),
            new=iso(expires_at),
            reason=reason,
        )
        await self.session.commit()
        return order

    # ---- configuration (AC-6.3)
    async def update_config(
        self, current: SystemConfig, section: str, body: dict
    ) -> dict:
        key = section.replace("-", "_")
        model = type(getattr(current, key))
        if set(body) != set(model.model_fields):
            raise _invalid(
                "body", f"Send every field: {', '.join(model.model_fields)}."
            )
        try:
            value = model.model_validate(body)
        except ValidationError as exc:
            raise validation_error(
                [
                    FieldError(".".join(map(str, e["loc"])), e["msg"])
                    for e in exc.errors()
                ]
            )
        dumped = value.model_dump(mode="json")
        if key in ("retention", "drafts", "upload_limits"):
            for name, v in dumped.items():
                if isinstance(v, int) and v <= 0:
                    raise _invalid(name, "Must be greater than 0.")
        if key == "upload_limits":
            types = [
                ALIASES.get(t.lower().lstrip("."), t.lower().lstrip("."))
                for t in value.allowed_file_types
            ]
            if not types or set(types) - set(SUPPORTED_TYPES):
                raise _invalid(
                    "allowed_file_types", "Empty or contains unsupported types."
                )
            dumped["allowed_file_types"] = list(dict.fromkeys(types))
        if key == "print_options":
            enabled = {p.code for p in value.paper_sizes if p.enabled}
            if (
                value.defaults.paper_size not in enabled
                or value.max_copies < 1
                or 1 not in value.pages_per_sheet
            ):
                raise _invalid(
                    "defaults",
                    "Need an enabled default paper size, max_copies >= 1 and 1 page/sheet.",
                )
        if key == "pricing" and (
            any(r.unit_price < 0 for r in value.rules)
            or any(f < 0 for f in value.finishing_fees.values())
        ):
            raise _invalid("pricing", "Prices cannot be negative.")
        data = current.model_dump(mode="json", exclude={"printers"})
        previous, data[key] = data[key], dumped
        row = await self.session.get(SystemConfigRow, 1) or SystemConfigRow(id=1)
        row.data, row.updated_at = data, utcnow()
        self.session.add(row)
        self._audit("config_updated", section=section, previous=previous, new=dumped)
        await self.session.commit()
        return dumped

    # ---- audit, reports, health (AC-7.3, FR-8)
    async def audit_logs(self, action, order_id, since, until, page, size):
        q = select(AuditLog).order_by(AuditLog.timestamp.desc())
        for value, clause in (
            (action, lambda: AuditLog.action == action),
            (order_id, lambda: AuditLog.order_id == order_id),
            (since, lambda: AuditLog.timestamp >= since),
            (until, lambda: AuditLog.timestamp <= until),
        ):
            if value:
                q = q.where(clause())
        rows, meta = await self._page(q, page, size)
        return [
            {
                "id": str(a.id),
                "timestamp": iso(a.timestamp),
                "actor_type": a.actor_type,
                "actor_user_id": str(a.actor_user_id) if a.actor_user_id else None,
                "action": a.action,
                "order_id": str(a.order_id) if a.order_id else None,
                "details": a.details,
                "client_ip": a.client_ip,
            }
            for a in rows
        ], meta

    async def summary(self, since: datetime, until: datetime) -> dict:
        rows = (
            await self.session.execute(
                select(
                    Order.status,
                    Order.payment_status,
                    func.count(),
                    func.sum(Order.total),
                )
                .where(Order.created_at >= since, Order.created_at <= until)
                .group_by(Order.status, Order.payment_status)
            )
        ).all()
        by_status: dict[str, int] = {}
        for status, _, count, _ in rows:
            by_status[status] = by_status.get(status, 0) + count
        return {
            "from": iso(since),
            "to": iso(until),
            "orders": sum(by_status.values()),
            "by_status": by_status,
            "paid_total": money(sum(t for _, p, _, t in rows if p == "paid") or 0),
        }

    async def health(self, storage) -> dict:
        await self.session.execute(text("SELECT 1"))
        disk = shutil.disk_usage(storage.root)
        files = {}
        for area in storage.AREAS:
            sizes = [
                p.stat().st_size for p in (storage.root / area).iterdir() if p.is_file()
            ]
            files[area] = {"files": len(sizes), "bytes": sum(sizes)}
        overdue = await self.session.scalar(
            select(func.count())
            .select_from(Order)
            .where(
                Order.retention_expires_at <= utcnow(),
                Order.status != OrderStatus.EXPIRED.value,
            )
        )
        return {
            "database": "ok",
            "storage": files,
            "overdue_deletions": overdue,
            "disk": {"total_bytes": disk.total, "free_bytes": disk.free},
        }
