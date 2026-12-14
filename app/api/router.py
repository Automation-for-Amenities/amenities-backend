from fastapi import APIRouter, Request

from app.domains.administration.router import router as admin_router
from app.domains.identity.router import router as identity_router
from app.domains.orders.drafts.router import router as drafts_router
from app.domains.orders.orders.account_router import router as account_router
from app.domains.orders.orders.router import router as orders_router
from app.domains.orders.orders.staff_router import router as staff_router
from app.domains.printing.router import router as printing_router
from app.shared.responses import iso, ok
from app.shared.utils import utcnow

api_router = APIRouter()


@api_router.get("/health", tags=["guest"])  # G-01 | NFR-2, AC-8.3
async def health(request: Request):
    return ok(request, {"status": "ok", "time": iso(utcnow())})


api_router.include_router(identity_router)
api_router.include_router(drafts_router)
api_router.include_router(orders_router)
api_router.include_router(staff_router)
api_router.include_router(printing_router)
api_router.include_router(account_router)
api_router.include_router(admin_router)
