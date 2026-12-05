
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from app.config import settings
from app.domains.orders.models import Order
from app.domains.orders.repository import OrderRepository
from app.domains.orders.schemas import OrderCreate


class OrderService:

    def __init__(self, db: Session):
        self.db = db
        self.repository = OrderRepository(db)

    def create_order(self, data: OrderCreate) -> Order:

        expires_at = (
            datetime.now(UTC)
            + timedelta(hours=settings.DEFAULT_RETENTION_HOURS)
        )

        order = Order(
            customer_name=data.customer_name,
            phone_number=data.phone_number,
            expires_at=expires_at
        )

        try:
            self.repository.create(order)
            self.db.commit()
            self.db.refresh(order)

            return order

        except Exception:
            self.db.rollback()
            raise

    def get_order(self, order_id: UUID) -> Order | None:
        return self.repository.get_by_id(order_id)

    def get_all_orders(self) -> list[Order]:
        return self.repository.get_all()

    