from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.administration.models import AuditLog
from app.shared.enums import ActorType, AuditAction
from app.shared.utils import new_id, utcnow


def record_audit(session: AsyncSession, action: AuditAction, *, actor_type: ActorType = ActorType.GUEST,
                 actor_user_id: str | None = None, order_id: str | None = None,
                 details: dict | None = None, client_ip: str | None = None) -> None:
    """Adds the entry to the caller's transaction; the caller commits."""
    session.add(AuditLog(id=new_id("log"), timestamp=utcnow(), actor_type=actor_type.value,
                         actor_user_id=actor_user_id, action=action.value, order_id=order_id,
                         details=details, client_ip=client_ip))
