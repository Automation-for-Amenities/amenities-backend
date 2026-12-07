from typing import Annotated

from fastapi import APIRouter, Request, status
from fastapi.params import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.identity.schemas import CreateUser, LoginRequest, TokenResponse, UserResponse
from app.domains.identity.services import UserService
from app.dependencies import get_session
from app.shared.responses import ok

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register_user(data: CreateUser,request: Request, db: Annotated[AsyncSession, Depends(get_session)]):
    service = UserService(db)
    print("==========================")
    res = await service.register_user(data)
    return res


@router.post("/login", response_model=TokenResponse, status_code=status.HTTP_200_OK)
async def login_user(data: LoginRequest, db: Annotated[AsyncSession, Depends(get_session)]):
    service = UserService(db)
    return service.login(data)


@router.get("/users", response_model=list[UserResponse], status_code=status.HTTP_200_OK)
async def get_users(db: Annotated[AsyncSession, Depends(get_session)]):
    service = UserService(db)
    return service.get_all_users()


@router.get("/users/{user_id}", response_model=UserResponse, status_code=status.HTTP_200_OK)
async def get_user_by_id(user_id: str, db: Annotated[AsyncSession, Depends(get_session)]):
    service = UserService(db)
    return service.get_user_by_id(user_id)