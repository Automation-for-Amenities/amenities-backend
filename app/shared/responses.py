from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


def ok(request: Request, data: Any, status_code: int = 200) -> JSONResponse:
    return JSONResponse(
        {"success": True, "data": data, "meta": {"request_id": getattr(request.state, "request_id", None)}},
        status_code=status_code)


def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def money(value: Decimal) -> str:
    return f"{value:.2f}"
