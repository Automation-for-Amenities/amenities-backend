import secrets

from fastapi import Request


async def request_context(request: Request, call_next):
    request.state.request_id = request.headers.get("X-Request-ID") or f"req_{secrets.token_hex(4)}"
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"  # status/order/file responses, Catalogue 1.3
    return response
