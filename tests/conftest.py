import io
import json

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from pypdf import PdfWriter

from app.config import Settings
from app.infrastructure.database.base import Base
from app.main import create_app

API = "/api/v1/public"


def make_pdf(pages: int) -> bytes:
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(595, 842)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def make_png(size: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + b"0" * size


@pytest_asyncio.fixture
async def app(tmp_path):
    settings = Settings(
        _env_file=None, APP_NAME="PrintShop (test)", APP_ENV="test", DEBUG=False, APP_VERSION="0.0.0",
        DB_HOST="x", DB_PORT=5432, DB_NAME="x", DB_USER="x", DB_PASSWORD="x",
        SECRET_KEY="test", ACCESS_TOKEN_EXPIRE_MINUTES=15, ALGORITHM="HS256",
        API_V1_PREFIX="/api/v1", CORS_ORIGINS=[], UPLOAD_DIRECTORY=str(tmp_path / "data"),
        MAX_UPLOAD_SIZE_MB=20, ALLOWED_FILE_EXTENSIONS=[".pdf", ".docx", ".jpg", ".jpeg", ".png"],
        DEFAULT_RETENTION_HOURS=48, MAX_FILES_PER_ORDER=10, HOST="127.0.0.1", PORT=8000, SWEEPER_ENABLED=False,
        CONVERTER_ENABLED=False)
    application = create_app(settings, database_url=f"sqlite+aiosqlite:///{tmp_path / 't.db'}")
    async with application.state.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield application
    await application.state.engine.dispose()


@pytest_asyncio.fixture
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False),
                           base_url="http://test") as c:
        yield c


async def new_draft(client):
    r = await client.post(f"{API}/drafts")
    assert r.status_code == 201, r.text
    d = r.json()["data"]
    return d["draft_id"], {"X-Draft-Token": d["draft_token"]}


async def upload(client, did, headers, pdf=None, settings=None, name="a.pdf", pages=3):
    files = {"file": (name, pdf if pdf is not None else make_pdf(pages), "application/octet-stream")}
    data = {"settings": json.dumps(settings)} if settings else {}
    return await client.post(f"{API}/drafts/{did}/files", files=files, data=data, headers=headers)


def staged_files(app):
    return list((app.state.settings.UPLOAD_PATH / "staging").iterdir())


def order_files(app):
    return list((app.state.settings.UPLOAD_PATH / "orders").iterdir())


import time as _time
import uuid

import jwt


def auth(app, role="operator", sub="usr_staff1"):
    s = app.state.settings
    token = jwt.encode({"sub": sub, "role": role, "exp": int(_time.time()) + 600}, s.SECRET_KEY, algorithm=s.ALGORITHM)
    return {"Authorization": f"Bearer {token}"}


def idem():
    return {"Idempotency-Key": uuid.uuid4().hex}


async def submit_order(client, files=1, pages=2, contact=None, settings=None):
    did, h = await new_draft(client)
    for i in range(files):
        r = await upload(client, did, h, name=f"doc{i}.pdf", pages=pages, settings=settings)
        assert r.status_code == 201, r.text
    body = {"payment_method": "counter"}
    if contact:
        body["contact"] = contact
    r = await client.post(f"{API}/drafts/{did}/submit", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()["data"]


# --- User authentication helpers ---
async def register_user(client, customer_name="Test User", phone_number="+27123456789", email="test@example.com", password="password123"):
    """Register a new user and return the token response."""
    r = await client.post(
        f"{API}/auth/register",
        json={
            "customer_name": customer_name,
            "phone_number": phone_number,
            "email": email,
            "password": password
        }
    )
    return r


async def login_user(client, phone_number="+27123456789", password="password123"):
    """Login a user and return the token response."""
    r = await client.post(
        f"{API}/auth/login",
        json={
            "phone_number": phone_number,
            "password": password
        }
    )
    return r


async def auth_user(client, phone_number="+27123456789", password="password123"):
    """Register and login a user, returning the auth headers."""
    await register_user(client, phone_number=phone_number, password=password)
    r = await login_user(client, phone_number=phone_number, password=password)
    assert r.status_code == 200, r.text
    token = r.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}
