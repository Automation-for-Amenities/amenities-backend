from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


def ok(request: Request, data: Any, status_code: int = 200, meta: dict | None = None) -> JSONResponse:
    m = {"request_id": getattr(request.state, "request_id", None), **(meta or {})}
    return JSONResponse({"success": True, "data": data, "meta": m}, status_code=status_code)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def money(value: Decimal) -> str:
    return f"{value:.2f}"
