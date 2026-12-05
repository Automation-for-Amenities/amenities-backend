
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.orders.models import User


class UserRepository:

    def __init__(self, db: Session):
        self.db = db

    def create(self, job: User) -> User:
        self.db.add(job)
        self.db.flush()
        return job

    def get_by_id(self, job_id: UUID) -> User | None:

        statement = select(User).where(
            User.id == job_id
        )

        return self.db.scalar(statement)

    def get_all(self, limit: int = 50) -> list[User]:

        statement = (
            select(User)
            .order_by(User.created_at.desc())
            .limit(limit)
        )

        return list(self.db.scalars(statement).all())
