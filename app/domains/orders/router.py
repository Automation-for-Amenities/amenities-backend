
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.dependencies import get_session
from app.domains.orders.schemas import OrderCreate, OrderResponse
from app.domains.orders.service import OrderService

router = APIRouter(
    prefix="/orders",
    tags=["Orders"]
)


@router.post(
    "",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED
)
def create_job(
    data: OrderCreate,
    db: Annotated[Session, Depends(get_session)]
):

    service = OrderService(db)

    return service.create_job(data)


@router.get(
    "/{job_id}",
    response_model=OrderResponse
)
def get_job(
    job_id: UUID,
    db: Annotated[Session, Depends(get_session)]
):

    service = OrderService(db)

    job = service.get_job(job_id)

    if job is None:
        raise HTTPException(
            status_code=404,
            detail="Print job not found"
        )

    return job


@router.get(
    "",
    response_model=list[OrderResponse]
)
def get_all_jobs(
    db: Annotated[Session, Depends(get_session)]
):

    service = OrderService(db)

    return service.get_all_jobs()
