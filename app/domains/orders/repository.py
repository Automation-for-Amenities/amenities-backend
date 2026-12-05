
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.orders.models import Order


class OrderRepository:

    def __init__(self, db: Session):
        self.db = db

    def create(self, job: Order) -> Order:
        self.db.add(job)
        self.db.flush()
        return job

    def get_by_id(self, job_id: UUID) -> Order | None:

        statement = select(Order).where(
            Order.id == job_id
        )

        return self.db.scalar(statement)

    def get_all(self, limit: int = 50) -> list[Order]:

        statement = (
            select(Order)
            .order_by(Order.created_at.desc())
            .limit(limit)
        )

        return list(self.db.scalars(statement).all())
