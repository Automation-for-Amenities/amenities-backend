from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.administration.models import AuditLog
from app.shared.enums import ActorType, AuditAction
from app.shared.utils import new_uuid, utcnow


def _as_uuid(value: UUID | str | None) -> UUID | None:
    if value is None:
        return None
    return value if isinstance(value, UUID) else UUID(str(value))


def record_audit(
    session: AsyncSession,
    action: AuditAction,
    *,
    actor_type: ActorType = ActorType.GUEST,
    actor_user_id: UUID | str | None = None,
    order_id: UUID | str | None = None,
    details: dict | None = None,
    client_ip: str | None = None,
) -> None:
    """Adds the entry to the caller's transaction; the caller commits."""
    session.add(
        AuditLog(
            id=new_uuid(),
            timestamp=utcnow(),
            actor_type=actor_type.value,
            actor_user_id=_as_uuid(actor_user_id),
            action=action.value,
            order_id=_as_uuid(order_id),
            details=details,
            client_ip=client_ip,
        )
    )
