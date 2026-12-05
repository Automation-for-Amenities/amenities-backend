
from sqlalchemy.orm import Session

from app.domains.identity.repository import UserRepository


class UserService:
    def __init__(self,db:Session):
        self.db = db
        self.repository = UserRepository(db)

    def register_user(self, ):
        # Logic to register a new user
        pass

    def get_all_users(self):
        return self.repository.get_all_users()

    def get_user_by_id(self, user_id: str):
        return self.repository.get_user_by_id(user_id)