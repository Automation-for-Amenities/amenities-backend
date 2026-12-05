from typing import Annotated

from fastapi import APIRouter, status
from fastapi.params import Depends
from sqlalchemy.orm import Session

from app.domains.identity.schemas import CreateUser, UserResponse
from app.domains.identity.services import UserService
from app.infrastructure.database.session import get_db

router = APIRouter(prefix="/register", tags=["Users"])


@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register_user(data: CreateUser, db: Annotated[Session, Depends(get_db)]):
    service = UserService(db)
    return service.register_user(data)

@router.get("", response_model=list[UserResponse], status_code=status.HTTP_200_OK)
def get_users(db: Annotated[Session, Depends(get_db)]):
    service = UserService(db)
    return service.get_all_users()

@router.get("/{user_id}", response_model=UserResponse, status_code=status.HTTP_200_OK)
def get_user_by_id(user_id: str, db: Annotated[Session, Depends(get_db)]):
    service = UserService(db)
    return service.get_user_by_id(user_id)